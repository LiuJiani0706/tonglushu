"""Scheduling checks, separate from the real-agent acceptance scripts."""

from copy import deepcopy
import pytest
from fastapi import HTTPException
from backend.dynamic import build
from test_booking_changes import booked
from test_api import A, B, action, read


def change(t, text, kind, n=1):
    return build(
        t, dict(request=text, target_item_id=t["published"]["items"][n]["id"]), kind
    )


@pytest.mark.parametrize(
    "text,kind,expected",
    [
        ("往后推半小时，晚餐别动", "delay", "13:00"),
        ("堵车晚了２０分钟", "delay", "12:50"),
        ("迟到一刻钟", "delay", "12:45"),
        ("延后一个半小时", "delay", "14:00"),
        ("提前十分钟", "earlier", "12:20"),
        ("提前一刻钟", "earlier", "12:15"),
        ("改成下午三点半", "at", "15:30"),
        ("改为 15:10", "at", "15:10"),
        ("跳过这站吧", "remove", None),
        ("景山不去了，晚餐不动", "remove", None),
    ],
)
def test_dynamic_scope(client, text, kind, expected):
    t, _ = booked(client)
    initial = deepcopy(t)
    old = t["published"]["items"]
    p = change(t, text, kind)
    assert t == initial
    assert (
        next((i["time"] for i in p["items"] if i["id"] == old[1]["id"]), None)
        == expected
    )
    assert p["items"][0] == old[0] and p["items"][-1] == old[-1]
    if expected == "13:00":
        assert p["items"][2]["time"] == "13:59"


@pytest.mark.parametrize(
    "text,kind",
    [
        ("不要取消", "remove"),
        ("还没想好", "remove"),
        ("不想推迟半小时", "delay"),
        ("能不能提前十分钟", "earlier"),
        ("取消又提前", "remove"),
        ("如果堵车晚点半小时", "delay"),
        ("把北海往后推半小时", "delay"),
        ("把北海公园取消", "remove"),
        ("提前半小时", "delay"),
        ("延迟十五个小时", "delay"),
        ("推迟半小时，改为下午两点", "at"),
        ("第二天上午九点", "at"),
        ("推迟半小时或二十分钟", "delay"),
        ("晚点，几分钟吧", "delay"),
        ("故宫的票改到下午了，想多睡一会儿", "rest"),
        ("今天的酒店想改签", "reflow"),
    ],
)
def test_ambiguous_request_or_wrong_model_answer(client, text, kind):
    t, _ = booked(client)
    with pytest.raises(HTTPException):
        change(t, text, kind)


def test_locked_and_unknown_duration(client):
    t, _ = booked(client)
    with pytest.raises(HTTPException):
        change(t, "取消", "remove", 0)
    with pytest.raises(HTTPException):
        change(t, "推迟20分钟", "delay", 0)
    del t["materials"][1]["duration_minutes"]
    p = change(t, "往后推半小时", "delay")
    assert p["items"][2] == t["published"]["items"][2] and "待核实" in p["explanation"]


def test_rebook_then_dynamic_and_stale_selection(client, monkeypatch):
    t, b = booked(client)
    action(client, t, "booking_change", **b)
    s = read(client, t)
    p = change(s, "按新预约顺延后面的行程", "reflow", 0)
    assert [i["time"] for i in p["items"]] == ["10:00", "13:04", "14:03", "18:00"]
    action(client, t, "generate", mode="mock", code=409)
    monkeypatch.setenv("TLS_PLANNER", "jiuwenswarm")
    payload = dict(
        version=1,
        mode="real",
        strategy="dynamic",
        target_item_id=b["item_id"],
        text="调整后续",
    )
    action(client, t, "generate", code=409, **payload)
    action(client, t, "generate", B, 403, **payload, draft_id=s["draft"]["id"])
    action(
        client,
        t,
        "generate",
        code=409,
        **dict(payload, version=0),
        draft_id=s["draft"]["id"]
    )
    assert read(client, t) == s
