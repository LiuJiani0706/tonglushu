"""One private in-app reminder for a published booking. Test actual wall-clock delivery."""

from datetime import datetime, timedelta, timezone
from time import sleep, monotonic
from fastapi.testclient import TestClient
import pytest
from backend import store
from backend.app import app
from test_api import A, B, join, action, generate, read, create


def booking(c):
    day = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
    t = create(c, day, day)
    join(c, t)
    for i, place in enumerate(["预约馆", "候选公园"]):
        action(
            c,
            t,
            "material",
            place=place,
            booked=i == 0,
            confirmed=True,
            date=day,
            time=["11:30", "13:00"][i],
        )
    d = generate(c, t)["draft"]
    action(c, t, "publish", draft_id=d["id"], accept=True)
    return t, dict(version=1, item_id=d["items"][0]["id"], lead_minutes=30)


def test_reminders_are_private_versioned_and_deduplicated(client):
    t, fields = booking(client)
    rev = read(client, t)["planning_revision"]
    for _ in range(2):
        action(client, t, "remind", B, **fields)
    s = read(client, t, B)
    assert read(client, t)["reminders"] == [] and len(s["reminders"]) == 1
    assert s["planning_revision"] == rev
    r = s["reminders"][0]
    assert (
        r["trigger_at"] == t["start"] + "T03:00:00+00:00" and r["status"] == "scheduled"
    )
    d = generate(client, t)["draft"]
    action(client, t, "publish", draft_id=d["id"], accept=True)
    assert read(client, t, B)["reminders"][0]["status"] == "cancelled"
    action(client, t, "remind", B, 409, **fields)


@pytest.mark.parametrize("lead", [0, True, 1441, 1.5])
def test_bad_reminder(client, lead):
    t, fields = booking(client)
    action(client, t, "remind", B, 422, **dict(fields, lead_minutes=lead))
    assert not read(client, t, B)["reminders"]


def test_reminder_requires_current_booking_and_cancel_on_revocation(client):
    t, fields = booking(client)
    s = read(client, t)
    action(
        client,
        t,
        "remind",
        B,
        422,
        **dict(fields, item_id=s["published"]["items"][1]["id"])
    )
    action(client, t, "remind", B, **fields)
    action(client, t, "delete_material", id=s["materials"][0]["id"])
    assert read(client, t, B)["reminders"][0]["status"] == "cancelled"
    action(client, t, "remind", B, 422, **fields)


def test_real_timer_recovers_future_reminder_and_fires_once(client):
    t, fields = booking(client)
    action(client, t, "remind", B, **fields)
    # Compress only the stored due time so the test need not wait two days.
    with store.transaction() as con:
        doc = store.get(con, t["id"])
        due = datetime.now(timezone.utc) + timedelta(seconds=1.5)
        doc["reminders"][0]["trigger_at"] = due.isoformat()
        store.save(con, doc)
    with TestClient(app) as after_restart:
        assert read(after_restart, t, B)["reminders"][0]["status"] == "scheduled"
        deadline = monotonic() + 8
        while monotonic() < deadline:
            sleep(0.12)
            r = read(after_restart, t, B)["reminders"][0]
            if r["status"] == "fired":
                break
        assert r["status"] == "fired" and datetime.fromisoformat(r["fired_at"]) >= due
        print(
            "booking timer, compressed due:", due.isoformat(), "fired:", r["fired_at"]
        )
    with TestClient(app) as restarted:
        assert (
            read(restarted, t, B)["reminders"] == [r]
            and read(restarted, t)["version"] == 1
        )
