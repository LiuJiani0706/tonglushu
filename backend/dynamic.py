"""Bounded same-day replanning. The model interprets, the server verifies and schedules."""

from copy import deepcopy
import json
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict
from . import routing
from .domain import require, protect_plan, carried_periods
from .proposals import locked
from .request_times import (
    TimeRequestError,
    normalized,
    scoped_clock,
    _spoken_number,
    _CLOCK,
    _ORDINAL,
    _DAY,
    _DATE,
    _PERIOD,
    _RELATIVE_DAY,
    _SCOPE_WORDS,
    _day,
    ordinal_stop,
)
from .timing import applicable, minutes, unambiguous


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["delay", "earlier", "at", "remove", "rest", "reflow", "clarify"]


def prompt(row, text):
    return (
        '只做单标签分类，不要输出时刻、地点、分钟数、理由或其他字段。只输出 JSON {"intent":"英文动作名"}。'
        "delay=明确推迟多久或晚点，earlier=提前多久，at=指定新钟点，remove=不去此站，"
        "rest=没指定时刻而要睡懒觉或晚出门，reflow=保持起点不动按行程重排之后的站，"
        "clarify=矛盾或不清楚。后面顺延是附带要求时优先回答起点动作。保留其他预约不是起点动作。"
        + json.dumps(dict(start=row["place"], request=text), ensure_ascii=False)
        + " 只能有 intent 这一个键。允许的值为 delay, earlier, at, remove, rest, reflow, clarify。"
    )


def check(value, detail):
    if not value:
        raise TimeRequestError(detail)


def selected(base, target):
    row = next((x for x in base["items"] if x["id"] == target), None)
    require(
        row and row["status"] in ("计划", "候选", "已预订"), "请选择当天的起点", 409
    )
    return row


def admission(t, b, planner, target, text):
    require(
        planner in ("swarm", "jiuwenswarm") and t.get("published") and text,
        "动态调整需要正式行程、调整说明和真实双智能体服务",
    )
    draft = t.get("draft")
    require(
        type(b.get("version")) is int
        and b["version"] == t["version"]
        and (draft or {}).get("id") == b.get("draft_id")
        and not (draft or {}).get("stale"),
        "行程已变化，请先核对当前草稿",
        409,
    )
    base = draft or t["published"]
    row = selected(base, target)
    require(len(text) <= 300, "请用一句话说明当天的调整")
    target_clauses(text, row, base["items"], t)
    return {"strategy": "dynamic", "draft_id": (draft or {}).get("id")}


# Accept conversational edits only after resolving all places and ordinals.
# An unknown place must not silently become the selected stop.
_DYNAMIC_WORDS = re.compile(
    r"按新预约|按预约|按路程|按路线|从这站开始|顺延|重排|重新安排|调整后续|"
    r"后面的?|后续的?|之后|接下来|接着排|往后排|起点|开始|"
    r"我们|路上|有点堵车|有点堵|堵车|堵了|迟到|晚了|晚到|晚走|早走|早到|往后推|往前挪|"
    r"早出发|晚出发|晚点出门|晚点出发|晚些出门|晚些出发|晚出门|别太早|不想早|多睡|睡懒觉|睡|一会儿?|出门|"
    r"不想去|不去|跳过|删掉|移除|去掉|放弃|不要|不想|还是|想|了|吧|呢|晚|"
    r"[零一二两三四五六七八九十半\d]+(?:个半|个)?(?:小时|分钟|刻钟)|"
    + _SCOPE_WORDS.pattern
)
_KEEP = re.compile(r"别动|不动|不变|保持原样|照旧|保留|别改|不要改|不要动")
_MISMATCH = "文字中的地点或序号和所选起点无法对应，请核对起点，或只写改动要求。"


def target_clauses(text, row, rows, t):
    """Use the same draft, choice list and pre-edit day as the H5 picker."""
    choices = [i for i in rows if i["status"] in ("计划", "候选", "已预订")]
    names = {}
    for stop in choices:
        name = re.sub(r"\s+", "", normalized(stop["place"]))
        short = re.sub(r"(公园|博物院|博物馆)$", "", name)
        for label in {name, short if len(short) >= 2 else name}:
            if label:
                names.setdefault(label, []).append(stop)
    # Match the longest known label once, even when two names overlap.
    matcher = (
        re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))))
        if names
        else None
    )
    edits = []
    keep = set()
    pending = t.get("pending_booking") or {}
    for clause in re.split(r"[,。;、\n]", normalized(text)):
        part = re.sub(r"\s+", "", clause)
        if not part:
            continue
        labels = matcher.findall(part) if matcher else []
        rest = matcher.sub(" ", part) if matcher else part
        if any(p.search(rest) for p in (_DAY, _DATE, _RELATIVE_DAY)):
            check(
                _day(rest, t) == row["day"],
                "要求中的日期与所选起点不是同一天，请核对。",
            )
        markers = list(_ORDINAL.finditer(rest))
        ids = {ordinal_stop(m, choices, row["day"])["id"] for m in markers}
        check(len(ids) <= 1, _MISMATCH)
        for label in labels:
            matches = [i for i in names[label] if i["day"] == row["day"]]
            if ids:
                matches = [i for i in matches if i["id"] in ids]
            check(len(matches) == 1, _MISMATCH)
            ids.add(matches[0]["id"])
        rest = _ORDINAL.sub(" ", _DAY.sub(" ", rest))
        rest = _DATE.sub(" ", rest)
        # A confirmed ticket change may provide context, never a second edit.
        if (
            pending.get("change") == "move"
            and ids == {pending["item_id"]}
            and re.fullmatch(
                r"\s*的?票(?:已(?:经)?)?改(?:到|成|为)(?:上午|下午|晚上)了", rest
            )
        ):
            continue
        if _KEEP.search(rest):
            qualifier = _KEEP.sub("", rest)
            check(
                not re.sub(
                    r"请|把|的|其他|其它|其余|别的|后面|所有|原来|预约|行程|安排|时间|晚上|订好|餐厅|晚饭|吧|[ !]",
                    "",
                    qualifier,
                ),
                _MISMATCH,
            )
            if not ids and re.search("晚饭|餐厅", rest):
                keep.update(
                    i["id"] for i in choices if re.search("晚饭|晚餐|餐厅", i["place"])
                )
            keep.update(ids)
            if re.search("其他|其它|其余|别的|后面", rest):
                keep.update(i["id"] for i in choices if i != row)
            continue
        check(not ids or ids == {row["id"]}, _MISMATCH)
        words = _PERIOD.sub(" ", _CLOCK.sub(" ", rest))
        check(not _DYNAMIC_WORDS.sub("", words).strip(), _MISMATCH)
        if rest.strip():
            edits.append(rest.strip())
    return ",".join(edits), keep


def request_value(intent, text, row, rows, t):
    # The selected item is authoritative. Never treat another named stop as it.
    raw = re.sub(r"\s+", "", normalized(text))
    check(
        not re.search(
            "别推迟|暂不|算了|还没|不打算|不需要|不必|不要提前|别提前|不想取消|别删|不删|不跳过|别跳过|不往后|别往后|没晚点|不想推迟|能不能|可不可以|改天|换一天|下周|[?？]",
            raw,
        ),
        "请确认要调整后，再明确说明改动",
    )
    if re.search("(票|预约|酒店|车次).{0,6}(?<!别)(?<!不)(?<!要)(改|换|取消|退)", raw):
        pending = t.get("pending_booking")
        check(
            pending
            and pending["change"] == "move"
            and ("已" in raw or "了" in raw)
            and not re.search("想改|取消|退", raw),
            "单凭描述不能变更预约，请先核对凭证，并从已订项目登记变更。",
        )
    q, preserved = target_clauses(text, row, rows, t)
    check(row["id"] not in preserved or intent == "reflow", "不能同时保留并改动同一站")
    check(
        q
        and not re.search(
            r"别取消|不(?:想|要)?取消|不要推迟|不推迟|不要延|是否|要不要|如果|[?？]|明天|后天|次日|第.{1,3}天|改签|退票|改约|\d+月\d+|\d+-\d+-\d+",
            q,
        ),
        "请明确当天的改动。已订事项请单独登记变更。",
    )
    delta = re.findall(
        r"(半|[零一二两三四五六七八九十\d]+)(个半|个)?(小时|分钟|刻钟)", q
    )
    remove = bool(re.search("取消|不去了?|不想去|跳过|删掉|去掉|移除|放弃这站", q))
    sooner = bool(re.search("提前|往前|早到|早出发|早走", q))
    later = bool(
        re.search(
            "推迟|延迟|延误|晚点|顺延|延后|推后|往后|晚到|晚走|晚出发|迟到|堵车|晚了|晚半|晚[0-9一二三四五六七八九十两]",
            q,
        )
    )
    clock = bool(
        re.search(
            r"\d\s*:|[一二两三四五六七八九十\d]点|[一二两三四五六七八九十\d]时(?!长)", q
        )
    )
    check(
        sum(map(bool, [delta, remove, clock])) <= 1
        and not (sooner and later and "顺延" not in q)
        and not (clock and re.search("推迟|延迟|延误|提前|往前|往后", q)),
        "一次请只改一个起点，取消和改时请分开",
    )
    if row["id"] in locked(rows, t):
        check(
            intent == "reflow" and not (delta or clock or remove or sooner),
            "已订项目不可自动改动，请通过「预约已变更」登记事实。",
        )
    if intent == "reflow":
        check(
            not (delta or clock or remove or sooner)
            and re.search("顺延|重排|重新安排|调整后|后面|后续|接着排|往后排", q),
            "请写明如何调整，例如按路程顺延后面的行程",
        )
        return row["time"], preserved
    if intent == "remove":
        check(remove and not (sooner or later), "取消意图不明确，原行程已保留")
        return None, preserved
    if intent == "at":
        check(clock, "请写明起点的目标时刻")
        first = re.split(r"[,，](?:后面|后续|之后|接下来|其余)", q)[0]
        target = scoped_clock(first, rows, row, t)
        check(target and target != row["time"], "请给出不同的新时刻")
        return target, preserved
    check(
        row["time"] and not (clock or remove),
        "该站缺少原时刻或要求不明确，请指定具体时间",
    )
    if intent == "rest":
        check(
            not delta
            and re.search("睡|晚点出|晚出|别太早|不想早|晚些出", q)
            and row["time"] < "10:30",
            "晚出发只适用于 10:30 前的可调整站点",
        )
        return "10:30", preserved
    check(
        intent in ("delay", "earlier")
        and len(delta) == 1
        and (sooner if intent == "earlier" else later and not sooner),
        "请明确推迟或提前多久，例如推迟半小时",
    )
    value, unit, period = delta[0]
    check(unit != "个半" or period == "小时", "请写明小时或分钟")
    amount = _spoken_number(value) if not value.isdigit() else int(value)
    if value == "半":
        check(period == "小时", "请写明分钟数")
        amount = 30
    elif period == "小时":
        amount = amount * 60 + (30 if unit == "个半" else 0)
    elif period == "刻钟":
        amount *= 15
    new = minutes(row["time"]) + (amount if intent == "delay" else -amount)
    check(amount > 0 and 0 <= new < 1440, "不能自动跨日，请核实日期")
    return f"{new//60:02}:{new%60:02}", preserved


def build(t, run, intent):
    base = t["draft"] or t["published"]
    rows = deepcopy(base["items"])
    anchor = selected({"items": rows}, run["target_item_id"])
    clock, keep = request_value(intent, run["request"], anchor, rows, t)
    day = routing.groups(rows)[anchor["day"]]
    start = day.index(anchor)
    protected = locked(rows, t) | keep
    opt = routing.inherit(base.get("routing") or routing.options(""))
    explanation = []
    if clock is None:
        rows.remove(anchor)
        explanation.append("移除" + anchor["place"] + "，保留其余时刻")
    else:
        check(clock, "请先补齐起点时刻")
        if anchor["time"] != clock:
            explanation.append(f"{anchor['place']}改到 {clock}")
            anchor["time"] = clock
        # Follow the original stop order even if the new start passes another stop.
        # A fixed appointment ends propagation. Unknown gaps are never zero.
        linked = applicable(rows, t["materials"], t["start"])
        for prev, cur in zip(day[start:], day[start + 1 :]):
            if cur["id"] in protected or not cur["time"]:
                break
            before, after = dict(prev, time="00:00"), dict(cur, time="23:59")
            edge = routing.describe(
                dict(items=[before, after], ideas=base.get("ideas", {})), t, opt
            )["legs"][cur["id"]]
            values = [
                s["duration_minutes"]
                for s in linked[prev["id"]]
                if s.get("duration_minutes")
            ]
            stay = unambiguous(values) if values else edge.get("visit_min")
            if stay is None or not edge.get("minutes"):
                explanation.append(
                    "到" + cur["place"] + "的路程或上一站停留时间待核实，后续未顺延"
                )
                break
            earliest = minutes(prev["time"]) + stay + edge["minutes"]
            check(earliest < 1440, "顺延将跨日，请手动核对；原行程已保留")
            if earliest <= minutes(cur["time"]):
                break
            cur["time"] = f"{earliest//60:02}:{earliest%60:02}"
            explanation.append(f"{cur['place']}顺延至 {cur['time']}")
    if not explanation:
        explanation.append("没有可自动顺延的相邻站点，请查看审核结果")
    p = dict(
        items=rows,
        explanation="。".join(explanation) + "。已订项目保持不变。",
        findings=[],
        requirements=[],
    )
    if base.get("ideas"):
        from .beijing_catalog import keep_ideas

        p["ideas"] = keep_ideas(p, base)
    p["periods"] = carried_periods(p, base)
    p["routing"] = routing.describe(p, t, opt)
    protect_plan(p, t, strict=True)
    return p
