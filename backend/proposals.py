"""Build source-bound candidates and apply bounded, data-only model proposals."""

from copy import deepcopy
from datetime import date
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .domain import uid, require, protect_plan
from .models import Plan
from .request_times import (
    TimeRequestError,
    check_requested_times,
    normalized,
    scoped_clock,
)
from .timing import minutes


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    index: int
    action: Literal["remove", "move"]
    time: str = Field(pattern=r"^(?:([01][0-9]|2[0-3]):[0-5][0-9])?$")


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    changes: list[Change] = Field(max_length=200)
    reason: str = Field(min_length=1, max_length=1000)


def candidates_for_trip(t, scope=""):
    items = deepcopy((t["published"] or {}).get("items", []))
    if scope:
        require(any(i["id"] == scope for i in items), "所选条目已过期", 409)
        return items
    history = t.get("history", [])
    seen = {sid for v in history for i in v["items"] for sid in i["source_ids"]}
    present = {sid for i in items for sid in i["source_ids"]}
    for s in t["materials"]:
        if not s["confirmed"] or s.get("deleted") or s["id"] in present:
            continue
        if s["id"] in seen and not s["booked"]:
            continue
        day = 1
        dated = t["start"] and s["date"]
        if dated:
            day = (
                date.fromisoformat(s["date"]) - date.fromisoformat(t["start"])
            ).days + 1
            require(
                1
                <= day
                <= (date.fromisoformat(t["end"]) - date.fromisoformat(t["start"])).days
                + 1,
                "资料日期超出旅行，请核对后再生成",
            )
        items.append(
            dict(
                id=uid(),
                day=day,
                time=s["time"] if t["start"] and (dated or not s["booked"]) else "",
                place=s["place"],
                note=s["note"],
                status="已预订" if s["booked"] and dated else "候选",
                source_ids=[s["id"]],
                lat=s["lat"],
                lng=s["lng"],
            )
        )
    places = {i["place"] for v in history for i in v["items"]} | {
        i["place"] for i in items
    }
    for m in t["members"]:
        wish = (m["preferences"] or {}).get("wish", "").strip()
        if m["active"] and wish and wish not in places:
            items.append(
                dict(
                    id=uid(),
                    day=1,
                    time="",
                    place=wish,
                    note=m["name"] + " 提出的愿望，尚未核对地点信息",
                    status="候选",
                    source_ids=[],
                    lat=None,
                    lng=None,
                )
            )
            places.add(wish)
    return items


def locked(items, t):
    booked = {
        s["id"]
        for s in t["materials"]
        if s.get("booked") and s["confirmed"] and not s.get("deleted")
    }
    return {
        i["id"]
        for i in items
        if i["status"] not in {"计划", "候选"} or booked.intersection(i["source_ids"])
    }


def apply_proposal(items, raw, t, target="", *, request="", fixed_windows=()):
    proposal = Proposal.model_validate(raw)
    protected = locked(items, t)
    updates = {}
    require(
        not t["published"] or len(proposal.changes) <= 1,
        "局部调整只能改动一项，请分次确认",
    )
    for change in proposal.changes:
        index = change.index
        require(
            1 <= index <= len(items) and index not in updates, "变更重复或不在候选范围"
        )
        original = items[index - 1]
        if original["id"] in fixed_windows:
            raise TimeRequestError("模型改变了只指定日期或时段的站点，请核对后重试。")
        require(original["id"] not in protected, "不能自动修改预约或已完成事项")
        require(not target or original["id"] == target, "调整超出了选定条目")
        require((change.action == "move") == bool(change.time), "变更时刻不匹配")
        updates[index] = (
            dict(original, time=change.time) if change.action == "move" else None
        )
    revised = [updates.get(n, i) for n, i in enumerate(items, 1)]
    plan = Plan(
        items=[i for i in revised if i is not None], explanation=proposal.reason
    ).model_dump()
    if not target:
        windows = {}
        fulfilled = check_requested_times(
            plan["items"], t, request, fill=True, protected=protected, windows=windows
        )
        if fulfilled or windows:
            plan["explanation"] = (
                f"已逐项核对 {len(fulfilled) + len(windows)} 站的日期和时间要求。营业和交通条件请另看审核结果。"
            )
            for i in plan["items"]:
                if i["id"] in windows and not i["time"]:
                    plan[
                        "explanation"
                    ] += f"第 {i['day']} 天{windows[i['id']]}去{i['place']}，具体时刻待定。"
    protect_plan(plan, t, strict=True)
    return plan


class Adjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["delay", "earlier", "at", "remove", "clarify"]
    minutes: int = Field(ge=0, le=1440)


class ClockAdjustment(BaseModel):
    """The model copies a clock, never converts it to a minute index."""

    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["at", "clarify"]
    clock: str = Field(max_length=5)


def apply_adjustment(items, raw, t, target, request):
    """The model interprets the request, never does clock arithmetic or chooses a different row."""
    request = normalized(request)
    index = next((k for k, i in enumerate(items, 1) if i["id"] == target), None)
    require(index, "所选条目已变化", 409)
    old = items[index - 1]
    require(target not in locked(items, t), "不能自动修改预约或已完成事项", 409)
    expected = scoped_clock(request, items, old, t)
    if isinstance(raw, dict) and "clock" in raw:
        absolute = ClockAdjustment.model_validate(raw)
        if (
            not expected
            or absolute.action != "at"
            or normalized(absolute.clock) != expected
        ):
            raise TimeRequestError("模型未能确认指定时刻，请重新写明这一站的目标时间。")
        cmd = Adjustment(action="at", minutes=minutes(expected))
    else:
        # Older clients/agents may still return a minute index for an absolute time.
        cmd = Adjustment.model_validate(raw)
    if expected and (cmd.action != "at" or cmd.minutes != minutes(expected)):
        raise TimeRequestError(f"模型提议与指定的 {expected} 不一致，请核对后重试。")
    if cmd.action == "clarify" or (cmd.action == "at" and not expected):
        raise TimeRequestError(
            "请用 24 小时制指定时刻，或明确要提前、推迟多少分钟或取消。"
        )
    explicit = re.findall(r"(?:推迟|延迟|延误|晚点|提前)\s*([0-9]+)\s*分钟", request)
    if explicit:
        require(
            len(explicit) == 1
            and cmd.minutes == int(explicit[0])
            and cmd.action == ("earlier" if "提前" in request else "delay"),
            "模型与要求的分钟数或调整方向不符",
            409,
        )
    if re.search(r"(?<!不要)(?<!不想)取消", request):
        require(cmd.action == "remove", "模型与要求的取消操作不符", 409)
    if cmd.action == "remove":
        require(
            cmd.minutes == 0
            and not re.search("不要取消|不取消|保留该站|不想取消", request),
            "取消意图不清晰",
            409,
        )
        change = dict(index=index, action="remove", time="")
        reason = f"提议移除{old['place']}，保留其余安排。"
    else:
        new = cmd.minutes
        if cmd.action != "at":
            require(old["time"] and new > 0, "缺少原时刻或调整分钟数", 409)
            new = minutes(old["time"]) + (new if cmd.action == "delay" else -new)
        require(0 <= new < 1440, "调整将跨日，请核对日期后手动修改", 409)
        clock = f"{new//60:02}:{new%60:02}"
        require(clock != old["time"], "时刻未发生改变，请核对", 409)
        change = dict(index=index, action="move", time=clock)
        reason = f"提议将{old['place']}调到 {clock}，保留其余安排。"
    return apply_proposal(items, dict(changes=[change], reason=reason), t, target)
