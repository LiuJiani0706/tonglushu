"""Regression cases for cross-clause times, selected stops and pre-fix drafts."""

from copy import deepcopy

import pytest

from backend import store
from backend.domain import MANUAL_TIME_REVIEW
from backend.models import Item, Plan
from backend.request_times import TimeRequestError, check_requested_times, scoped_clock
from test_api import B, action, create, join, read

TRIP = {"start": "2027-03-20", "end": "2027-03-21"}


def park(clock="", **changes):
    return Item(id="park", place="景山公园", day=1, time=clock).model_dump() | changes


@pytest.mark.parametrize(
    "text",
    [
        "第二天下午，15:00去景山公园",
        "第二天，15:00去景山公园",
        "第 2 天，下午，３：００去景山公园",
        "2027 年 3 月 21 日，下午3:00去景山公园",
        "请在3月21日下午；15:00去景山公园",
        "第二天，3月21日，15:00去景山公园",
    ],
)
def test_day_qualifier_applies_to_the_next_clock(text):
    stop = park()
    assert check_requested_times([stop], TRIP, text, fill=True) == {"park"}
    assert (stop["day"], stop["time"]) == (2, "15:00")
    assert check_requested_times([stop], TRIP, text) == {"park"}
    with pytest.raises(TimeRequestError):
        check_requested_times([park("15:00")], TRIP, text)


def test_clear_day_and_period_after_their_clock():
    stops = [park(), park(id="other", place="北海公园")]
    check_requested_times(
        stops, TRIP, "第二天下午，3:00去景山公园，09:00去北海公园", fill=True
    )
    assert [(s["day"], s["time"]) for s in stops] == [(2, "15:00"), (1, "09:00")]


@pytest.mark.parametrize(
    "prefix",
    [
        "明天",
        "明天下午",
        "周末",
        "次日",
        "第二天，第一天",
        "第二天，3 月 20 日",
        "第二天上午，下午",
        "第二天上午",
        "第三天",
        "3月22日",
        "下午，明天",
    ],
)
def test_ambiguous_day_or_period_does_not_fill_a_default(prefix):
    stop = park()
    with pytest.raises(TimeRequestError):
        check_requested_times([stop], TRIP, prefix + "，15:00去景山公园", fill=True)
    assert stop == park()


def test_booking_and_source_day_cannot_be_overwritten():
    for stop in (park("10:20", status="已预订"), park(source_ids=["ticket"])):
        before = deepcopy(stop)
        with pytest.raises(TimeRequestError):
            check_requested_times(
                [stop], TRIP, "第二天下午，15:00去景山公园", fill=True
            )
        assert stop == before


@pytest.mark.parametrize(
    "text",
    [
        "把北海公园改为17:00",
        "把首都博物馆改为17:00",
        "把景山改为17:00",
        "把景山公园东门改为17:00",
        "景山公园不变，改为17:00",
        "把北海公园推迟半小时",
        "取消首都博物馆",
        "取消第一站",  # 10:20 的博物馆在 15:00 的公园之前，即使存储顺序相反。
        "明天，改为17:00",
        "第二天下午，改为17:00",
        "从14:00改为17:00",
        "改为16:00或17:00",
        "保留首都博物馆，把北海公园改为17:00",
    ],
)
def test_scope_conflicts_must_request_clarification(text):
    stop = park("15:00")
    other = park("10:20", id="museum", place="首都博物馆")
    with pytest.raises(TimeRequestError) as err:
        scoped_clock(text, [stop, other], stop, TRIP)
    assert err.value.status_code == 409


def test_cancel_second_stop_in_timeline_order():
    stop = park("15:00")
    other = park("10:20", id="museum", place="首都博物馆")
    assert scoped_clock("取消第二站", [stop, other], stop, TRIP) is None


@pytest.mark.parametrize(
    "text",
    [
        "改为17:00",
        "请把这一站改为17:00",
        "把景山公园改为17:00，其他安排不变",
        "保留首都博物馆预约，只调整景山公园到17:00",
        "首都博物馆10:20不变，改为17:00",
        "从15:00改为17:00",
        "改为下午５：００",
        "第一天下午，改为5:00",
    ],
)
def test_omitted_name_and_protected_other_stop(text):
    stop = park("15:00")
    other = park("10:20", id="museum", place="首都博物馆")
    assert scoped_clock(text, [stop, other], stop, TRIP) == "17:00"


@pytest.mark.parametrize(
    "request_text,target,detail",
    [
        ("第二天下午，15:00去景山公园", "", "第 2 天"),
        ("明天，15:00去景山公园", "", "第几天"),
        ("把北海公园改为17:00", "park", "地点"),
    ],
)
def test_imported_draft_is_rechecked_before_publication(
    client, request_text, target, detail
):
    # Seed only the isolated test database. These are legacy fixtures, not model calls.
    t = create(client, **TRIP)
    join(client, t, B)
    reason = (
        "提议将景山公园调到 17:00，保留其余安排。"
        if target
        else "已逐项核对 1 个指定时刻。营业和交通条件请另看审核结果。"
    )
    with store.transaction() as db:
        state = store.get(db, t["id"])
        if target:
            original = dict(version=1, items=[park("15:00")], explanation="原计划")
            state.update(version=1, published=original, history=[original])
        state["runs"].append(
            dict(
                id="legacy",
                request=request_text,
                mode="real",
                status="succeeded",
                target_item_id=target,
                base_version=state["version"],
            )
        )
        state["draft"] = Plan(
            items=[park("17:00" if target else "15:00")], explanation=reason
        ).model_dump()
        state["draft"].update(id="old", run_id="legacy", base_version=state["version"])
        store.save(db, state)
    shown = read(client, t)
    assert (
        detail in shown["draft"]["explanation"] and detail in shown["draft"]["markdown"]
    )
    assert shown["runs"][-1]["original_explanation"] == reason
    assert "original_explanation" not in read(client, t, B)["runs"][-1]
    for manual in (False, True):
        with store.transaction() as db:
            state = store.get(db, t["id"])
            assert state["draft"]["explanation"] == reason
            state["draft"]["manually_adjusted"] = manual
            store.save(db, state)
        blocked = action(client, t, "publish", code=409, draft_id="old", accept=True)
        assert detail in blocked["detail"]
        assert read(client, t)["published"] == shown["published"]
    # A resave exposes the discrepancy. Only explicit acceptance may override it.
    action(client, t, "edit", draft_id="old", plan=shown["draft"])
    edited = read(client, t)["draft"]
    assert any(
        f["category"] == MANUAL_TIME_REVIEW and detail in f["evidence"]
        for f in edited["findings"]
    )
    action(client, t, "publish", code=409, draft_id=edited["id"], accept=False)
    action(client, t, "publish", draft_id=edited["id"], accept=True)
    assert read(client, t)["version"] == shown["version"] + 1
