"""An organizer records a completed external change. Never transact with a vendor."""

from copy import deepcopy
from datetime import date, timedelta
import re

from . import routing
from .domain import (
    carried_periods,
    changes,
    now,
    organizer,
    protect_plan,
    recheck,
    require,
    uid,
)


def confirm(t, member, body):
    organizer(t, member)
    draft = t.get("draft")
    require(
        t["published"] and not t.get("pending_booking"),
        "请先发布当前预约变更，再登记下一笔",
        409,
    )
    require(
        type(body.get("version")) is int
        and body["version"] == t["version"]
        and body.get("draft_id") == (draft or {}).get("id")
        and not (draft or {}).get("stale"),
        "行程有更新，请重新核对",
        409,
    )
    require(body.get("confirmed") is True, "请确认已在原平台完成变更")
    kind = body.get("change")
    require(kind in ("cancel", "move"), "请选择改期或取消")
    evidence = body.get("basis")
    require(
        isinstance(evidence, str) and 2 <= len(evidence.strip()) <= 160,
        "请填写简短依据，勿含订单号等个人信息",
    )
    evidence = evidence.strip()
    require(
        not re.search(
            r"\d{7,}|想改|想取消|打算|考虑|能否|还没|尚未|未成功|未确认|待确认|失败|待处理|申请中|没改|未改|未取消|[?？]",
            evidence,
        ),
        "仅登记已生效的变更，请去掉敏感号码或核实后再操作",
    )
    original = next(
        (x for x in t["published"]["items"] if x["id"] == body.get("item_id")), None
    )
    require(
        original and original["status"] == "已预订" and t["start"],
        "请选择正式版中的预约",
        409,
    )
    start = date.fromisoformat(t["start"])
    old_date = (start + timedelta(days=original["day"] - 1)).isoformat()
    sources = [
        s
        for s in t["materials"]
        if s["id"] in original["source_ids"]
        and s["booked"]
        and s["confirmed"]
        and not s["deleted"]
    ]
    require(
        len(sources) == 1
        and sources[0]["place"] == original["place"]
        and sources[0]["date"] == old_date
        and sources[0]["time"] == original["time"]
        and sources[0]["id"] == body.get("source_id"),
        "原预约依据已变化或不唯一，请先核对",
        409,
    )
    old = sources[0]
    base = draft or t["published"]
    rows = deepcopy(base["items"])
    row = next(x for x in rows if x["id"] == original["id"])
    record = dict(
        id=uid(),
        item_id=row["id"],
        place=row["place"],
        change=kind,
        old_date=old_date,
        old_time=original["time"],
        source_id=old["id"],
        member_id=member["id"],
        at=now(),
        basis=evidence,
        version=t["version"],
    )
    before = f"{row['place']} {old_date} {original['time'] or '时间待定'}"
    if kind == "cancel":
        require(not body.get("date") and not body.get("time"), "取消预约不能附带新时间")
        rows.remove(row)
        summary = before + " 已取消"
    else:
        dt, clock = body.get("date"), body.get("time")
        require(
            isinstance(dt, str)
            and re.fullmatch(r"\d{4}-\d\d-\d\d", dt)
            and isinstance(clock, str)
            and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock),
            "请填写实际日期与时刻",
        )
        try:
            day = (date.fromisoformat(dt) - start).days + 1
        except ValueError:
            require(False, "预约日期无效")
        require(t["start"] <= dt <= t["end"], "新预约不在本次旅行内")
        require((dt, clock) != (old_date, original["time"]), "预约时间没有变化")
        require(
            not any(
                s["confirmed"]
                and s["booked"]
                and not s["deleted"]
                and (s["place"], s["date"], s["time"]) == (row["place"], dt, clock)
                for s in t["materials"]
            ),
            "已有相同预约，请先核对",
            409,
        )
        # Keep the original source for history. Never copy old images, admission
        # deadlines, traffic assumptions, or free text to the new booking.
        new = {
            k: old[k]
            for k in ("kind", "place", "lat", "lng", "duration_minutes", "ticket_type")
            if k in old
        }
        new.update(
            id=uid(),
            owner=member["id"],
            date=dt,
            time=clock,
            confirmed=True,
            booked=True,
            source=evidence,
            source_date="",
            note="",
            image=None,
            shared=False,
            deleted=False,
            cutoff="",
            change_id=record["id"],
        )
        t["materials"].append(new)
        row.update(
            day=day,
            time=clock,
            source_ids=[new["id"] if s == old["id"] else s for s in row["source_ids"]],
            note="预约时间已更新，请按新凭证核对入场条件。",
        )
        record.update(date=dt, time=clock, new_source_id=new["id"])
        summary = before + f" → {dt} {clock}"
    old.update(confirmed=False, superseded=record["id"])
    record["summary"] = summary
    t["pending_booking"] = record
    plan = dict(
        id=uid(),
        items=rows,
        mode="manual",
        run_id=uid(),
        stale=False,
        base_version=t["version"],
        manually_adjusted=True,
        explanation="组织者确认预约变更。" + summary + "。其余安排仍需审核。",
    )
    plan["periods"] = carried_periods(plan, base)
    if base.get("ideas"):
        from .beijing_catalog import keep_ideas

        plan["ideas"] = keep_ideas(plan, base)
    plan["routing"] = routing.describe(
        plan, t, routing.inherit(base.get("routing") or routing.options(""))
    )
    recheck(plan, t)
    protect_plan(plan, t)
    plan["changes"] = changes(t["published"], plan)
    t["draft"] = plan
