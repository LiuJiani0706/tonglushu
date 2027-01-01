"""Independent time expectations, including requests with no HH:MM anywhere."""

from copy import deepcopy
import pytest

from backend import store
from backend.domain import MANUAL_TIME_REVIEW, plan_markdown
from backend.models import Item, Plan
from backend.request_times import TimeRequestError, check_requested_times, scoped_clock
from test_api import create, read, action

TRIP = dict(start="2027-03-20", end="2027-03-21")


def stop(place="景山公园", key="park", **values):
    return Item(id=key, place=place, day=1, **values).model_dump()


@pytest.mark.parametrize(
    "text,day,clock,period",
    [
        ("第二天下午去景山公园", 2, "", "下午"),
        ("第二天去景山公园", 2, "", ""),
        ("第二天下午三点去景山公园", 2, "15:00", ""),
        ("第二天下午3点去景山公园", 2, "15:00", ""),
        ("第 ２ 天，下午 ３ 点半去景山公园", 2, "15:30", ""),
        ("第二天，下午，景山公园", 2, "", "下午"),
        ("明明想在第二天的上午十点一刻去景山公园", 2, "10:15", ""),
        ("3月21号傍晚去景山公园吧", 2, "", "傍晚"),
        ("最后一天下午两点零五分去景山公园", 2, "14:05", ""),
        ("2027年3月21日下午三点二十分到景山公园", 2, "15:20", ""),
        ("D2 下午三点钟，去景山公园拍照", 2, "15:00", ""),
        ("景山公园，安排在第二天上午吧", 2, "", "上午"),
        ("去景山公园，放在第2天下午三点", 2, "15:00", ""),
        ("景山公园放第二天，下午三点半", 2, "15:30", ""),
        ("头一天去景山公园，上午九点", 1, "09:00", ""),
        ("第二日15时05分去景山公园", 2, "15:05", ""),
        ("第2天中午一点去景山公园", 2, "13:00", ""),
        ("第二天晚上七点三刻去景山公园", 2, "19:45", ""),
        ("第二天凌晨十二点半去景山公园", 2, "00:30", ""),
        ("第二天傍晚六点去景山公园", 2, "18:00", ""),
        ("第二天中午十二点去景山公园", 2, "12:00", ""),
        ("第二天早上8点去景山公园", 2, "08:00", ""),
        ("首日上午十点到景山公园", 1, "10:00", ""),
        ("三月二十一号下午去景山公园", 2, "", "下午"),
        ("二〇二七年三月二十一日下午三点半去景山公园", 2, "15:30", ""),
        ("我想21号下午去景山公园", 2, "", "下午"),
        ("二十一号早上八点去景山公园", 2, "08:00", ""),
        ("Day 2，景山公园安排在下午", 2, "", "下午"),
        ("第二天去景山公园，下午看日落", 2, "", "下午"),
        ("第二天坐地铁2号线去景山公园", 2, "", ""),
        ("3月21日上午坐地铁，十点到景山公园", 2, "10:00", ""),
    ],
)
def test_from_plain_chinese(text, day, clock, period):
    item = stop()
    windows = {}
    check_requested_times([item], TRIP, text, fill=True, windows=windows)
    assert (item["day"], item["time"], windows.get("park", "")) == (day, clock, period)
    check_requested_times([item], TRIP, text)
    with pytest.raises(TimeRequestError):
        check_requested_times([item | {"day": 3 - day}], TRIP, text)


@pytest.mark.parametrize(
    "text",
    [
        "明天下午去景山公园",
        "第二天上午或下午去景山公园",
        "第二天三点去景山公园",
        "第二天下午三点左右去景山公园",
        "第二天下午3点到5点去景山公园",
        "第二天下午三点或四点去景山公园",
        "第二天下午两三点去景山公园",
        "第二天下午三点六十分去景山公园",
        "第二天25点去景山公园",
        "第二天下午三点半到四点半去景山公园",
        "第二天下午三点多去景山公园",
        "第一天或第二天去景山公园",
        "3月22日下午去景山公园",
        "第二天上午去景山公园，第二天下午去景山公园",
        "第一天去景山公园，第二天再去景山公园",
        "第二天下午不去景山公园",
        "第二天下午去北海公园",
        "第二天上午十五点去景山公园",
        "第二天晚上十二点去景山公园",
        "第二天晚上12:00去景山公园",
        "第二天傍晚一点去景山公园",
        "第二天凌晨十点去景山公园",
        "第二天下午三点之前去景山公园",
        "第二天下午去景山公园，明天去北海公园",
        "三月二十二号下午去景山公园",
        "二十一号或者二十号去景山公园",
        "二〇二六年三月二十一号下午去景山公园",
        "21号上午三点和下午五点都可以去景山公园",
    ],
)
def test_uncertain_or_incompatible_requests(text):
    with pytest.raises(TimeRequestError):
        check_requested_times([stop()], TRIP, text, fill=True)


@pytest.mark.parametrize(
    "text",
    [
        "晚一点出门",
        "希望轻松一点",
        "保留这两站",
        "玩两个小时",
        "不要太累",
        "多留一点时间",
    ],
)
def test_not_a_clock(text):
    item = stop()
    assert not check_requested_times([item], TRIP, text, fill=True)
    assert item == stop()


def test_multiple_qualifiers_without_clocks():
    a, b = stop(), stop("北海公园", "bei")
    windows = {}
    check_requested_times(
        [a, b],
        TRIP,
        "第一天上午去北海公园，第二天下午去景山公园",
        fill=True,
        windows=windows,
    )
    assert windows == {"bei": "上午", "park": "下午"}
    assert [(s["day"], s["time"]) for s in (a, b)] == [(2, ""), (1, "")]
    with pytest.raises(TimeRequestError):
        check_requested_times([a, b], TRIP, "第二天下午", fill=True)


@pytest.mark.parametrize("delimiter", ["。", "；", "\n", "！"])
def test_trailing_clock_ends_with_the_sentence(delimiter):
    a, b = stop(), stop("北海公园", "bei")
    windows = {}
    check_requested_times(
        [a, b],
        TRIP,
        "第二天去景山公园，下午三点" + delimiter + "第一天去北海公园",
        fill=True,
        windows=windows,
    )
    assert (a["day"], a["time"]) == (2, "15:00")
    assert (b["day"], b["time"]) == (1, "")
    assert windows == {"bei": ""}


def test_each_place_before_its_own_day():
    a, b = stop(), stop("北海公园", "bei")
    windows = {}
    check_requested_times(
        [a, b],
        TRIP,
        "景山公园，第二天下午；北海公园，第一天上午",
        fill=True,
        windows=windows,
    )
    assert [a["day"], b["day"]] == [2, 1]
    assert windows == {"park": "下午", "bei": "上午"}


@pytest.mark.parametrize(
    "period,time", [("晚上", "13:00"), ("凌晨", "10:20"), ("下午", "23:00")]
)
def test_period_conflicts_with_existing_booking(period, time):
    item = stop(status="已预订", time=time)
    with pytest.raises(TimeRequestError):
        check_requested_times([item], TRIP, "第一天" + period + "去景山公园", fill=True)


def test_day_number_must_be_unique_across_months():
    with pytest.raises(TimeRequestError):
        check_requested_times(
            [stop()], TRIP | {"end": "2027-04-22"}, "21号下午去景山公园", fill=True
        )


def test_unconfirmed_date_can_be_set_but_not_overwritten():
    item = stop(source_ids=["material"])
    material = dict(id="material", confirmed=True, booked=False, date="")
    check_requested_times(
        [item], TRIP | {"materials": [material]}, "第二天下午去景山公园", fill=True
    )
    assert item["day"] == 2 and not item["time"]
    material["date"] = TRIP["end"]
    with pytest.raises(TimeRequestError):
        check_requested_times(
            [item], TRIP | {"materials": [material]}, "第一天去景山公园", fill=True
        )


def test_do_not_move_or_assign_a_time_to_a_booking():
    item = stop(time="10:20", status="已预订", source_ids=["voucher"])
    before = deepcopy(item)
    for text in (
        "第二天下午去景山公园",
        "第一天下午去景山公园",
        "第一天上午十一点去景山公园",
    ):
        with pytest.raises(TimeRequestError):
            check_requested_times([item], TRIP, text, fill=True)
    assert item == before


def test_named_adjustments():
    item = stop(time="15:00")
    for text in (
        "改成下午四点半",
        "把景山公园从下午三点改到下午四点半",
        "改为16点30分",
    ):
        assert scoped_clock(text, [item], item, TRIP) == "16:30"
    for text in ("第二天下午四点半", "改到三点", "改到下午三点多", "改为四点或五点"):
        with pytest.raises(TimeRequestError):
            scoped_clock(text, [item], item, TRIP)


@pytest.mark.parametrize(
    "text",
    ["第二天下午去景山公园", "第二天下午三点去景山公园", "第二天下午3点去景山公园"],
)
def test_existing_wrong_draft_cannot_publish_with_generic_consent(client, text):
    t = create(client, **TRIP)
    with store.transaction() as db:
        state = store.get(db, t["id"])
        state["runs"].append(
            dict(
                id="prior",
                request=text,
                mode="real",
                status="succeeded",
                base_version=0,
            )
        )
        d = Plan(items=[stop()], explanation="请求已纳入第二天安排").model_dump()
        d.update(
            id="old",
            run_id="prior",
            base_version=0,
            mode="real",
            markdown=plan_markdown(d),
        )
        state["draft"] = d
        store.save(db, state)
    shown = read(client, t)["draft"]
    assert "请求已纳入" not in shown["markdown"] and "核" in shown["explanation"]
    action(client, t, "publish", code=409, draft_id="old", accept=True)
    assert read(client, t)["published"] is None
    shown["items"][0].update(day=2, time="15:00" if "点" in text else "")
    action(client, t, "edit", draft_id="old", plan=shown)
    edited = read(client, t)["draft"]
    assert not any(f["category"] == MANUAL_TIME_REVIEW for f in edited["findings"])
    action(client, t, "publish", draft_id=edited["id"], accept=True)
    saved = read(client, t)["published"]
    assert "## 第 2 天" in saved["markdown"] and "## 第 1 天" not in saved["markdown"]
    assert ("15:00" if "点" in text else "下午") in saved["markdown"]
