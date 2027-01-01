"""Scope is checked against the exact stops shown, before any model result is used."""

from copy import deepcopy
import pytest
from backend import dynamic
from backend.request_times import TimeRequestError
from test_api import action, read
from test_booking_changes import booked


def stops():
    return [
        dict(id=str(n), place=name, day=1, time=tm, status=status, source_ids=[])
        for n, (name, tm, status) in enumerate(
            [
                ("故宫博物院", "09:00", "已预订"),
                ("景山公园", "12:30", "候选"),
                ("北海公园", "13:30", "计划"),
                ("晚餐", "18:00", "已预订"),
            ]
        )
    ]


def value(text, intent="delay", rows=None):
    rows = rows or stops()
    selected = next(i for i in rows if i["id"] == "1")
    return dynamic.request_value(
        intent,
        text,
        selected,
        rows,
        dict(start="2031-04-04", end="2031-04-05", materials=[]),
    )


@pytest.mark.parametrize(
    "text,intent",
    [
        ("把颐和园推迟半小时", "delay"),
        ("第三站推迟半小时", "delay"),
        ("取消第三站", "remove"),
        ("把颐和园取消", "remove"),
        ("帮我移除颐和园吧", "remove"),
        ("颐和园不去了", "remove"),
        ("麻烦把天坛提前一刻钟", "earlier"),
        ("取消第３站", "remove"),
        ("跳过最后一站", "remove"),
        ("第十站推后半小时", "delay"),
        ("把北海往后推半小时", "delay"),
        ("取消第一站", "remove"),
        ("第二站和第三站都取消", "remove"),
        ("第二站颐和园推迟半小时", "delay"),
        ("景山公园第三站推迟半小时", "delay"),
        ("取消倒数第二站", "remove"),
        ("明天的第二站取消", "remove"),
        ("第二天第二站推迟半小时", "delay"),
        ("推迟半小时，第二站不动", "delay"),
        ("把景山公园东门推迟半小时", "delay"),
        ("把颐和园取消，晚餐别动", "remove"),
        ("颐和园顺延后面的行程", "reflow"),
        ("取消紫禁城", "remove"),
        ("把颐和园改到下午三点", "at"),
        ("把颐和园往后挪30分钟", "delay"),
        ("跳过第0站", "remove"),
        ("把颐和园提前半小时，故宫不动", "earlier"),
        ("第3站，取消", "remove"),
        ("第二站提前十分钟，第三站也提前", "earlier"),
    ],
)
def test_wrong_or_ambiguous_never_applied(text, intent):
    with pytest.raises(TimeRequestError):
        value(text, intent)


@pytest.mark.parametrize(
    "text,intent,new",
    [
        ("把景山公园推迟半小时", "delay", "13:00"),
        ("推迟半小时，晚餐别动", "delay", "13:00"),
        ("路上堵车了，往后推半小时，晚餐不动", "delay", "13:00"),
        ("我们堵车了，推迟半小时，晚饭不要动", "delay", "13:00"),
        ("有点堵车，晚到半小时", "delay", "13:00"),
        ("请帮我把第 ２ 站推迟半小时", "delay", "13:00"),
        ("第一天第二站推迟半小时", "delay", "13:00"),
        ("第二站改到下午三点", "at", "15:00"),
        ("景山提前一刻钟", "earlier", "12:15"),
        ("把第二站景山公园取消", "remove", None),
        ("取消第2站", "remove", None),
        ("景山不去了，晚餐不动", "remove", None),
        ("这站不去了，保留晚餐", "remove", None),
        ("推迟二十分钟，后面顺延", "delay", "12:50"),
        ("堵车晚了２０分钟", "delay", "12:50"),
    ],
)
def test_matched_requests(text, intent, new):
    assert value(text, intent)[0] == new


def test_visible_order_ties_duplicate_and_keep():
    rows = list(reversed(stops()))
    assert value("推迟半小时，晚饭不要动", rows=rows)[1] == {"3"}
    assert value("第二站推迟半小时，第三站不动", rows=rows) == ("13:00", {"2"})
    rows[1]["time"] = "10:00"
    with pytest.raises(TimeRequestError):
        value("第二站推迟半小时", rows=rows)
    assert value("第三站推迟半小时", rows=rows)[0] == "13:00"
    for time in ("", "12:30"):
        rows[1]["time"] = rows[2]["time"] = time
        with pytest.raises(TimeRequestError):
            value("取消第二站", "remove", rows)
    rows = stops()
    rows[2]["place"] = "景山公园"
    with pytest.raises(TimeRequestError):
        value("把景山公园推迟半小时", rows=rows)
    rows = stops()
    rows[2]["day"] = 2
    assert value("第二站推迟半小时", rows=rows)[0] == "13:00"
    assert value("第二站改到下午三点", "at", rows)[0] == "15:00"
    rows[1]["time"] = "08:00"
    assert value("我想晚点出门", "rest", rows)[0] == "10:30"


def test_invalid_target_preflight_preserves_current_draft(client, monkeypatch):
    t, _ = booked(client)
    monkeypatch.setenv("TLS_PLANNER", "jiuwenswarm")
    anchor = t["published"]["items"][1]["id"]
    payload = dict(version=1, mode="real", strategy="dynamic", target_item_id=anchor)
    for text in ("把颐和园取消", "第三站推迟半小时", "保留预约，跳过第三站"):
        action(client, t, "generate", code=409, **payload, text=text)
        assert read(client, t) == t
    action(client, t, "restore", version=1)
    d = read(client, t)["draft"]
    p = deepcopy(d)
    p["items"][2]["time"] = "11:30"
    action(client, t, "edit", draft_id=d["id"], plan=p)
    state = read(client, t)
    body = payload | dict(draft_id=state["draft"]["id"])
    action(client, t, "generate", code=409, **body, text="取消第二站")
    assert read(client, t) == state
    assert (
        dynamic.admission(state, body, "jiuwenswarm", anchor, "取消第三站")["strategy"]
        == "dynamic"
    )
