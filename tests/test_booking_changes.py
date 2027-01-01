from copy import deepcopy
from uuid import uuid4

import pytest

from test_api import A, B, action, create, generate, join, read


def booked(c):
    t = create(c, "2031-04-04", "2031-04-05")
    join(c, t)
    for name, clock, duration, locked in [
        ("故宫博物院", "09:00", 180, True),
        ("景山公园", "12:30", 45, False),
        ("北海公园", "13:30", 60, False),
        ("晚餐", "18:00", 60, True),
    ]:
        action(
            c,
            t,
            "material",
            place=name,
            time=clock,
            duration_minutes=duration,
            date=t["start"],
            confirmed=True,
            booked=locked,
            source="测试资料",
        )
    d = generate(c, t)["draft"]
    action(c, t, "publish", draft_id=d["id"], accept=True)
    t = read(c, t)
    original = t["published"]["items"][0]
    return t, dict(
        version=1,
        item_id=original["id"],
        source_id=original["source_ids"][0],
        change="move",
        confirmed=True,
        basis="已核对新票面",
        date=t["start"],
        time="10:00",
    )


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"confirmed": False}, 422),
        ({"confirmed": 1}, 422),
        ({"version": 0}, 409),
        ({"change": "cancel"}, 422),
        ({"basis": "我想改到下午"}, 422),
        ({"basis": ""}, 422),
        ({"date": "2031-04-06"}, 422),
        ({"date": "2031-02-29"}, 422),
        ({"time": "24:30"}, 422),
        ({"time": "09:00"}, 422),
        ({"source_id": "wrong"}, 409),
        ({"draft_id": "outdated"}, 409),
        ({"item_id": "other"}, 409),
    ],
)
def test_invalid_booking_preserves_version(client, changes, code):
    t, b = booked(client)
    action(client, t, "booking_change", code=code, **{**b, **changes})
    assert read(client, t) == t


@pytest.mark.parametrize("kind", ["move", "day", "cancel"])
def test_booking_lifecycle(client, kind):
    c = client
    t, b = booked(c)
    if kind == "cancel":
        b.update(change=kind, date="", time="")
    elif kind == "day":
        b.update(date=t["end"])
    action(c, t, "booking_change", B, 403, **b)
    action(c, t, "remind", B, version=1, item_id=b["item_id"], lead_minutes=30)
    key = uuid4().hex
    post = lambda: c.post(
        "/api/trips/" + t["id"] + "/action",
        headers=A,
        json=dict(op="booking_change", key=key, **b),
    )
    result = post()
    assert result.status_code == 200, result.text
    assert post().json() == result.json()
    state = read(c, t, B)
    assert state["reminders"][0]["status"] == "cancelled"
    assert state["published"] == t["published"] and state["history"] == t["history"]
    d = state["draft"]
    assert d["id"] == result.json()["draft_id"]
    assert d["items"][-1] == t["published"]["items"][-1]
    if kind == "cancel":
        assert len(d["items"]) == 3 and "故宫" not in [i["place"] for i in d["items"]]
    else:
        assert d["items"][0]["time"] == "10:00"
        assert d["items"][0]["day"] == (2 if kind == "day" else 1)
        assert d["items"][0]["source_ids"] != [b["source_id"]]
    action(c, t, "restore", version=1, code=409)
    action(c, t, "booking_change", code=409, **b)
    bad = deepcopy(d)
    bad["items"] = t["published"]["items"]
    action(
        c, t, "edit", draft_id=d["id"], plan=bad, code=409 if kind == "cancel" else 422
    )
    action(c, t, "publish", B, 403, draft_id=d["id"], accept=True)
    action(c, t, "edit", draft_id=d["id"], plan=d)
    action(c, t, "publish", code=409, draft_id=d["id"], accept=True)
    action(c, t, "publish", draft_id=read(c, t)["draft"]["id"], accept=True)
    final = read(c, t, B)
    assert final["version"] == 2 and not final.get("pending_booking")
    assert final["history"][0] == t["published"]
    assert final["booking_changes"][0]["summary"] in final["published"]["markdown"]
    action(c, t, "restore", version=1, code=409)
    action(c, t, "restore", version=2)
    assert read(c, t)["draft"]["items"] == final["published"]["items"]
