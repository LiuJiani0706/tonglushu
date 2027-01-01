"""Travel intervals use dated member-supplied evidence, never assumed transfer times."""

import pytest
from test_api import action, create, generate, read


def pair(c, tm="11:00", duration=60, transit=30):
    t = create(c)
    first = action(
        c,
        t,
        "material",
        confirmed=True,
        booked=True,
        place="甲馆",
        time="10:00",
        date=t["start"],
        duration_minutes=duration,
        source="甲场次",
    )
    action(
        c,
        t,
        "material",
        confirmed=True,
        place="乙园",
        time=tm,
        date=t["start"],
        source="人工核对",
        transit_minutes=transit,
        from_source_id=first["id"],
    )
    return t


def issues(draft):
    return {f["category"]: f for f in draft["findings"]}


@pytest.mark.parametrize(
    "tm, duration, transit, expected",
    [
        ("10:05", 10, 5, "活动重叠"),
        ("10:52", 60, 10, "活动重叠"),
        ("11:00", 61, 20, "活动重叠"),
        ("13:00", 200, 30, "活动重叠"),
        ("10:00", 15, 5, "活动重叠"),
        ("11:00", 60, 1, "交通时间不足"),
        ("12:30", 120, 35, "交通时间不足"),
        ("11:29", 60, 30, "交通时间不足"),
        ("10:59", 30, 30, "交通时间不足"),
        ("14:00", 200, 41, "交通时间不足"),
    ],
)
def test_intervals_and_recheck_after_edit(client, tm, duration, transit, expected):
    t = pair(client, tm, duration, transit)
    d = generate(client, t)["draft"]
    problem = issues(d)[expected]
    assert problem["item_id"] == d["items"][1]["id"] and problem["status"] == "待处理"
    assert "甲馆" in problem["evidence"] and "乙园" in problem["evidence"]
    d["items"][1]["time"] = "16:00"
    action(client, t, "edit", draft_id=d["id"], plan=d)
    assert not set(issues(read(client, t)["draft"])) & {
        "交通时间不足",
        "活动重叠",
        "交通时间未知",
    }


def test_exact_fit_and_revoked_evidence(client):
    t = pair(client, "11:30")
    s = generate(client, t)
    assert not set(issues(s["draft"])) & {"交通时间不足", "活动重叠", "交通时间未知"}
    action(client, t, "delete_material", id=s["materials"][0]["id"])
    action(
        client,
        t,
        "material",
        place="丙站",
        time="10:00",
        date=t["start"],
        confirmed=True,
        duration_minutes=60,
    )
    d = generate(client, t)["draft"]
    assert "交通时间未知" in issues(d) and "交通时间不足" not in issues(d)


@pytest.mark.parametrize(
    "fields",
    [
        dict(duration_minutes=-1),
        dict(duration_minutes=True),
        dict(transit_minutes=5),
        dict(from_source_id="other-trip", transit_minutes=5, source="人工"),
        dict(closed="false"),
        dict(closed=True),
        dict(confirmed="false"),
    ],
)
def test_invalid_evidence(client, fields):
    action(client, create(client), "material", code=422, place="馆", **fields)


def test_closed_only_on_confirmed_day(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        confirmed=True,
        place="展馆",
        date=t["start"],
        closed=True,
        source="合成示例公告",
    )
    d = generate(client, t)["draft"]
    assert "闭馆冲突" in issues(d)
    d["items"][0]["day"] = 2
    action(client, t, "edit", draft_id=d["id"], plan=d)
    other = issues(read(client, t)["draft"])
    assert "闭馆冲突" not in other and "营业与预约待核实" in other


def test_unknown_booking_date_never_assigned_clock_time(client):
    t = create(client)
    action(
        client, t, "material", place="车站", booked=True, confirmed=True, time="08:30"
    )
    i = generate(client, t)["draft"]["items"][0]
    assert i["time"] == "" and i["status"] == "候选"


def test_cancelled_and_separate_days_are_not_adjacent(client):
    t = pair(client)
    d = generate(client, t)["draft"]
    d["items"][1]["day"] = 2
    action(client, t, "edit", draft_id=d["id"], plan=d)
    d = read(client, t)["draft"]
    assert not set(issues(d)) & {"交通时间不足", "交通时间未知", "活动重叠"}
    d["items"][1].update(day=1, status="取消")
    action(client, t, "edit", draft_id=d["id"], plan=d)
    assert not set(issues(read(client, t)["draft"])) & {
        "交通时间不足",
        "交通时间未知",
        "活动重叠",
    }


def test_known_overnight_overlap_and_exact_midnight(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        place="深夜活动",
        confirmed=True,
        date=t["start"],
        time="23:45",
        duration_minutes=30,
    )
    action(
        client,
        t,
        "material",
        place="次日车次",
        confirmed=True,
        date="2026-12-02",
        time="00:05",
    )
    d = generate(client, t)["draft"]
    problem = issues(d)["活动重叠"]
    assert "10 分钟" in problem["impact"] and problem["item_id"] == d["items"][1]["id"]
    d["items"][1]["time"] = "00:15"
    action(client, t, "edit", draft_id=d["id"], plan=d)
    assert "活动重叠" not in issues(read(client, t)["draft"])


def test_wrong_day_explicit_cutoff_not_reused(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        place="临时展",
        confirmed=True,
        date=t["start"],
        time="17:00",
        cutoff="16:00",
    )
    d = generate(client, t)["draft"]
    assert "停止入场冲突" in issues(d)
    d["items"][0]["day"] = 2
    action(client, t, "edit", draft_id=d["id"], plan=d)
    fresh = issues(read(client, t)["draft"])
    assert "停止入场冲突" not in fresh and "营业与预约待核实" in fresh
