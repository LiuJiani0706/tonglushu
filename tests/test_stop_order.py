"""Dates, time bands and ordinals belong to a stop on the pre-edit timeline."""

from copy import deepcopy

import pytest

from backend.domain import validate_run_times
from backend.models import Item
from backend.proposals import apply_adjustment, apply_proposal
from backend.request_times import TimeRequestError, check_requested_times, scoped_clock

TRIP = dict(
    start="2027-03-20", end="2027-03-21", materials=[], members=[], published=None
)


def stop(key, clock="", day=1, **fields):
    places = {"bei": "北海公园", "jing": "景山公园", "museum": "首都博物馆"}
    return Item(
        id=key, place=places.get(key, key), time=clock, day=day, **fields
    ).model_dump()


@pytest.mark.parametrize(
    "text,selected",
    [
        ("第一站改为18:00", "jing"),
        ("第 ２ 站改为18:00", "bei"),
        ("最后一站改为18:00", "bei"),
        ("第一天第二站改为18:00", "bei"),
        ("3月20日，第一站改为18:00", "jing"),
    ],
)
def test_ordinal_uses_published_time_not_storage_or_proposed_order(text, selected):
    items = [stop("bei", "17:00"), stop("jing", "15:00")]
    original = deepcopy(items)
    trip = TRIP | dict(published=dict(items=items))
    for row in items:
        if row["id"] != selected:
            with pytest.raises(TimeRequestError):
                scoped_clock(text, items, row, trip)
    plan = apply_adjustment(
        items, dict(action="at", clock="18:00"), trip, selected, text
    )
    assert plan["items"] == [
        s | {"time": "18:00"} if s["id"] == selected else s for s in original
    ]
    assert items == original
    run = dict(mode="real", request=text, base_version=1, target_item_id=selected)
    validate_run_times(plan, run, trip)
    history = [dict(version=1, items=items), dict(version=2, **plan)]
    validate_run_times(plan, run, trip | dict(history=history, published=plan))


def test_legacy_wrong_ordinal_is_rejected_at_publication():
    items = [stop("bei", "17:00"), stop("jing", "15:00")]
    run = dict(
        mode="real", request="第一站改为18:00", base_version=1, target_item_id="bei"
    )
    with pytest.raises(TimeRequestError):
        validate_run_times(
            dict(items=[stop("bei", "18:00"), items[1]]),
            run,
            TRIP | dict(published=dict(items=items)),
        )


@pytest.mark.parametrize(
    "text,selected,allowed",
    [
        ("第一站改为18:00", 0, False),
        ("第一站改为18:00", 1, False),
        ("最后一站改为18:00", 2, False),
        ("第二天第一站改为18:00", 0, True),
        ("第一天，第一站改为18:00", 1, True),
        ("3月21日最后一站改为18:00", 2, True),
        ("第一天第二站改为18:00", 1, False),
        ("第二天第一站改为18:00", 1, False),
        ("第一天最后一站改为18:00", 1, True),
        ("改为18:00", 2, True),
    ],
)
def test_day_scoped_numbering(text, selected, allowed):
    items = [stop("bei", "09:00", 2), stop("jing", "15:00"), stop("museum", "10:20", 2)]
    if allowed:
        assert scoped_clock(text, items, items[selected], TRIP) == "18:00"
    else:
        with pytest.raises(TimeRequestError):
            scoped_clock(text, items, items[selected], TRIP)


@pytest.mark.parametrize("clock", ["", "17:00"])
def test_tied_slots_require_a_name_but_unrelated_tie_does_not(clock):
    items = [stop("bei", clock), stop("jing", clock), stop("museum", "10:20")]
    for text, i in [("第二站改为18:00", 0), ("最后一站改为18:00", 1)]:
        with pytest.raises(TimeRequestError):
            scoped_clock(text, items, items[i], TRIP)
    assert scoped_clock("第一站改为18:00", items, items[2], TRIP) == "18:00"
    assert scoped_clock("把景山公园改为18:00", items, items[1], TRIP) == "18:00"


def test_pending_after_timed_and_booking_counts_in_order():
    items = [
        stop("bei"),
        stop("jing", "15:00"),
        stop("museum", "10:20", status="已预订"),
    ]
    assert scoped_clock("最后一站改为18:00", items, items[0], TRIP) == "18:00"
    assert scoped_clock("第二站推迟30分钟", items, items[1], TRIP) is None
    with pytest.raises(TimeRequestError):
        scoped_clock("取消第一站", items, items[0], TRIP)
    assert scoped_clock("取消最后一站", items, items[0], TRIP) is None


@pytest.mark.parametrize(
    "request_text",
    [
        "第一天上午去北海公园，第二天下午15:00去景山公园",
        "第一天，上午去北海公园，第二天下午，３：００去景山公园",
        "第一天上午去北海公园，第二天，15:00去景山公园",
        "第二天下午15:00去景山公园，第一天上午去北海公园",
    ],
)
def test_period_only_stop_is_independent(request_text):
    items = [stop("bei", source_ids=["source"]), stop("jing")]
    check_requested_times(items, TRIP, request_text, fill=True)
    assert [(s["day"], s["time"]) for s in items] == [(1, ""), (2, "15:00")]
    check_requested_times(items, TRIP, request_text)
    for key, value in [("day", 2), ("time", "17:30")]:
        with pytest.raises(TimeRequestError, match="北海公园"):
            check_requested_times(
                [items[0] | {key: value}, items[1]], TRIP, request_text
            )


def test_non_numeric_stop_uses_its_own_day_and_never_invents_a_clock():
    items = [stop("bei"), stop("jing")]
    text = "第二天上午去北海公园，第一天下午15:00去景山公园"
    check_requested_times(items, TRIP, text, fill=True)
    assert [(s["day"], s["time"]) for s in items] == [(2, ""), (1, "15:00")]
    plan = apply_proposal(items, dict(changes=[], reason="核对"), TRIP, request=text)
    assert "待定" in plan["explanation"] and "北海公园" in plan["explanation"]
    with pytest.raises(TimeRequestError):
        check_requested_times(items[1:], TRIP, text)


def test_conflicting_booked_time_is_not_moved():
    items = [stop("bei", "16:00", status="已预订"), stop("jing")]
    original = deepcopy(items)
    with pytest.raises(TimeRequestError, match="北海公园"):
        check_requested_times(
            items, TRIP, "第一天上午去北海公园，第二天15:00去景山公园", fill=True
        )
    assert items == original
