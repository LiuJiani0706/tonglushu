"""One-process SQLite demo, Beijing time. Delivery means persisted in-app state."""

import asyncio
from datetime import datetime, timezone, timedelta
import sqlite3

from . import store
from .domain import audit, require, uid

BEIJING = timezone(timedelta(hours=8))


def active_booking(t, item_id):
    item = next(
        (x for x in (t["published"] or {}).get("items", []) if x["id"] == item_id), None
    )
    if not item or item["status"] != "已预订" or not item["time"] or not t["start"]:
        return None
    local = datetime.fromisoformat(t["start"] + "T" + item["time"]).replace(
        tzinfo=BEIJING
    ) + timedelta(days=item["day"] - 1)
    if any(
        s["id"] in item["source_ids"]
        and s["confirmed"]
        and not s["deleted"]
        and s["booked"]
        and s["time"] == item["time"]
        and s["date"] == local.date().isoformat()
        and s["place"] == item["place"]
        for s in t["materials"]
    ):
        return local.astimezone(timezone.utc)
    return None


def schedule(t, member, b):
    require(
        type(b.get("version")) is int and b["version"] == t["version"],
        "正式版已变化",
        409,
    )
    lead = b.get("lead_minutes")
    require(type(lead) is int and 1 <= lead <= 1440, "提前分钟数须为 1 到 1440 的整数")
    when = active_booking(t, b.get("item_id"))
    require(when, "请选择有明确日期、时间和有效来源的正式预约")
    due = when - timedelta(minutes=lead)
    require(due > datetime.now(timezone.utc), "提醒时间已过，请重新设置", 409)
    records = t.setdefault("reminders", [])
    for r in records:
        if (
            r["member_id"] == member["id"]
            and r["item_id"] == b["item_id"]
            and r["status"] == "scheduled"
        ):
            if r["trigger_at"] == due.isoformat() and r["version"] == t["version"]:
                return r["id"]
            r["status"] = "cancelled"
    r = dict(
        id=uid(),
        member_id=member["id"],
        version=t["version"],
        item_id=b["item_id"],
        trigger_at=due.isoformat(),
        status="scheduled",
    )
    records.append(r)
    return r["id"]


def refresh(t, now=None):
    """Cancel invalidated reminders on writes. Only the timer may fire a reminder."""
    active = {m["id"] for m in t["members"] if m["active"]}
    changed = False
    for r in t.get("reminders", []):
        if r["status"] != "scheduled":
            continue
        when = active_booking(t, r["item_id"])
        if r["version"] != t["version"] or r["member_id"] not in active or not when:
            r["status"] = "cancelled"
        elif now and now >= when:
            r["status"] = "expired"
        elif now and now >= datetime.fromisoformat(r["trigger_at"]):
            r.update(status="fired", fired_at=now.isoformat())
        else:
            continue
        changed = True
    return changed


def tick():
    next_due = None
    with store.transaction() as con:
        now = datetime.now(timezone.utc)
        for t in store.all_trips(con):
            if refresh(t, now):
                audit(t, {"name": "系统"}, "remind")
                store.save(con, t)
            for r in t.get("reminders", []):
                if r["status"] == "scheduled":
                    due = datetime.fromisoformat(r["trigger_at"])
                    next_due = min(due, next_due) if next_due else due
    return next_due


async def serve(wakeup):
    while True:
        wakeup.clear()
        try:
            due = await asyncio.to_thread(tick)
            wait = (
                max(0, (due - datetime.now(timezone.utc)).total_seconds())
                if due
                else None
            )
            await asyncio.wait_for(wakeup.wait(), timeout=wait)
        except TimeoutError:
            continue
        except sqlite3.OperationalError:
            await asyncio.sleep(2)


async def notify(wakeup):
    wakeup.set()
