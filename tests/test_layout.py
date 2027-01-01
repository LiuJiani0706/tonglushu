"""Synthetic layouts. Do not copy real ticket text into these cases."""

import pytest


def parse(*fields):
    from backend.receipts import parse_observations

    return parse_observations(
        [
            dict(x=x / 100, y=y / 100, w=0.1, h=0.012, confidence=0.9, text=t)
            for x, y, t in fields
        ]
    )


def test_airport_departure_row_without_year():
    d = parse(
        (5, 3, "17:45"),
        (5, 15, "航班信息"),
        (5, 20, "8月6日 周五"),
        (5, 25, "09:21"),
        (25, 25, "甲城机场 T2"),
        (5, 40, "11:20"),
        (25, 40, "乙城机场"),
        (4, 55, "乘机人"),
        (4, 74, "下单时间 2025-03-16 18:20"),
    )
    assert [d[k] for k in ("ticket_type", "place", "time", "date", "date_hint")] == [
        "机票",
        "甲城机场T2",
        "09:21",
        "",
        "08-06",
    ]
    assert "date" in d["missing"]


def test_airport_change_not_silently_resolved():
    d = parse(
        (5, 15, "航班信息"),
        (5, 20, "8月6日 周五"),
        (5, 25, "09:21"),
        (25, 25, "甲城机场"),
        (5, 28, "10:10"),
        (5, 40, "11:20"),
        (25, 40, "乙城机场"),
    )
    assert not d["time"] and d["warnings"]


def test_train_departure_left_and_correct_date_not_purchase_or_ads():
    d = parse(
        (58, 11, "下单时间：2025.10.22"),
        (7, 23, "09:11"),
        (76, 23, "11:20"),
        (7, 27, "示例南站"),
        (43, 24, "G1234"),
        (8, 40, "发车时间：2026.01.01 星期一"),
        (8, 48, "检票口"),
        (8, 64, "酒店预订"),
        (9, 70, "5月2日入住"),
    )
    assert [d[k] for k in ("ticket_type", "place", "time", "date")] == [
        "火车票",
        "示例南站",
        "09:11",
        "2026-01-01",
    ]


def test_hotel_ambiguous_year_does_not_use_payment_timestamp():
    d = parse(
        (7, 18, "合成公寓（甲城店）"),
        (6, 33, "5月1日 周五 2晚 5月3日 周日"),
        (13, 36, "15:00后入住"),
        (50, 36, "11:00前离店"),
        (7, 44, "入住人"),
        (7, 50, "测试某人"),
        (32, 81, "2025-01-01 09:00"),
    )
    assert (
        d["ticket_type"] == "酒店"
        and d["date"] == ""
        and d["date_hint"] == "05-01"
        and d["time"] == "15:00"
    )
    assert d["place"] == "合成公寓(甲城店)" and "测试某人" not in str(d)


def test_hotel_overnight_range_requires_review():
    d = parse(
        (6, 16, "示例酒店"),
        (6, 48, "房型详情"),
        (6, 56, "8月6日 当地时间"),
        (6, 58, "14:00-次日02:00入住"),
        (76, 58, "11:00前离店"),
    )
    assert d["time"] == "" and d["time_window"] == ["14:00", "02:00"] and d["warnings"]


def test_inline_airport_range_and_no_purchase_timestamp():
    d = parse(
        (5, 12, "航班信息"), (6, 20, "单程"), (6, 26, "06月08日07:05 至06月08日09:20")
    )
    assert d["date_hint"] == "06-08" and d["time"] == "07:05" and not d["date"]


def test_english_train_multiple_legs_do_not_mix_or_disclose_passenger():
    d = parse(
        (5, 4, "From"),
        (85, 4, "To"),
        (5, 5, "Alpha"),
        (84, 5, "Beta"),
        (5, 10, "09:20"),
        (83, 10, "10:40"),
        (5, 25, "Name"),
        (50, 25, "Train No."),
        (5, 26, "Private Name"),
        (5, 31, "Boarding Date"),
        (5, 32, "2026-06-18"),
        (5, 54, "From"),
        (85, 54, "To"),
        (5, 55, "Beta"),
        (84, 55, "Alpha"),
        (5, 60, "15:30"),
        (83, 60, "16:30"),
        (5, 81, "Boarding Date"),
        (5, 82, "2026-06-20"),
    )
    assert (
        d["ticket_type"] == "火车票"
        and not d["place"]
        and not d["time"]
        and not d["date"]
    )
    assert [(s["place"], s["date"], s["time"]) for s in d["segments"]] == [
        ("Alpha", "2026-06-18", "09:20"),
        ("Beta", "2026-06-20", "15:30"),
    ]
    assert "Private" not in str(d)


def test_ambiguous_ticket_window_does_not_become_a_train_or_cutoff():
    d = parse(
        (3, 62, "Boarding Date/Time"),
        (40, 60, "2026-07-12(SUN)"),
        (40, 65, "(12:30~13:00)"),
        (3, 71, "Ticket Name"),
    )
    assert not d["ticket_type"] and not d["time"] and not d["cutoff"]
    assert d["time_window"] == ["12:30", "13:00"] and d["date"] == "2026-07-12"


@pytest.mark.parametrize("top", ["付款详情", "商品取件", "订单信息"])
def test_payment_or_pickup_is_not_a_trip(top):
    d = parse(
        (8, 10, top),
        (8, 20, "机场航站楼"),
        (8, 42, "日期"),
        (26, 42, "2026年7月3日"),
        (8, 62, "取件时间 11:30"),
        (8, 78, "推荐预订酒店"),
    )
    assert not any(d[k] for k in ["ticket_type", "place", "date", "time", "cutoff"])


def test_stay_with_split_name_and_two_month_day_rows():
    d = parse(
        (19, 32, "示例客栈(甲城"),
        (19, 34, "火车站北店)"),
        (5, 48, "双人间1间"),
        (8, 51, "两人入住"),
        (11, 57, "7月2日(周五)15:00后"),
        (11, 61, "7月3日(周六)12:00前"),
    )
    assert d["ticket_type"] == "酒店" and d["place"] == "示例客栈(甲城火车站北店)"
    assert d["date_hint"] == "07-02" and d["time"] == "15:00"


def test_second_from_with_low_confidence_does_not_merge_trips():
    from backend.receipts import parse_observations

    rows = [
        dict(x=0.1, y=y, confidence=p, text=t)
        for y, p, t in [
            (0.04, 0.8, "From"),
            (0.07, 0.7, "Alpha"),
            (0.09, 0.8, "09:20"),
            (0.25, 1, "Train No."),
            (0.31, 1, "Boarding Date"),
            (0.32, 1, "2026/06/18"),
            (0.54, 0.3, "From"),
            (0.55, 0.9, "Beta"),
            (0.6, 0.8, "18:30"),
            (0.81, 0.8, "Boarding Date"),
            (0.82, 1, "2026/06/19"),
        ]
    ]
    d = parse_observations(rows)
    assert len(d["segments"]) == 2 and all(
        s["date"] and s["time"] for s in d["segments"]
    )
