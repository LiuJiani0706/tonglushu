"""Bypass the Beijing fixture: dates across months, new wishes and stale drafts."""

from uuid import uuid4

from check_platform_http import A, B, C, action, join, pref, read
from check_request_times import generate, main
from check_natural_times import check, parse_export


def new(c, city, place, start, end):
    t = (
        c.post(
            "/api/trips",
            headers=A,
            json=dict(
                name=city + "小旅行",
                destination=city,
                person="小路",
                start=start,
                end=end,
            ),
        )
        .raise_for_status()
        .json()
    )
    for who in (B, C):
        join(c, t, who)
    action(c, t, "preferences", B, preferences=pref(wish=place))
    return t


def checked_publish(c, t, log, draft, expected):
    check(draft, expected)
    for role in (B, C):
        action(c, t, "publish", role, 403, draft_id=draft["id"], accept=True)
    key = uuid4().hex
    for _ in range(2):
        action(c, t, "publish", key=key, draft_id=draft["id"], accept=True)
    for role in (A, B, C):
        state = read(c, t, role)
        assert state["version"] == len(state["history"]) == 1
        assert state["draft"] is None
        for plan in [state["published"], state["history"][0]]:
            check(plan, expected)
        assert parse_export(state["published"]["markdown"]) == sorted(expected)
    log(
        "published_once",
        roles=3,
        member_http=403,
        repeats=2,
        expected=expected,
        markdown=state["published"]["markdown"],
    )


def run(c, log):
    for city, place, start, end, text, when in [
        (
            "杭州",
            "断桥残雪",
            "2027-01-30",
            "2027-02-02",
            "二月一号下午去断桥残雪看风景",
            (3, "", "下午"),
        ),
        (
            "成都",
            "人民公园",
            "2027-12-30",
            "2028-01-02",
            "2028年1月1号上午十点半去人民公园喝茶",
            (3, "10:30", ""),
        ),
        (
            "上海",
            "上海天文馆",
            "2028-02-28",
            "2028-03-01",
            "二月二十九日早上九点去上海天文馆",
            (2, "09:00", ""),
        ),
        (
            "西安",
            "大唐不夜城",
            "2027-04-29",
            "2027-05-01",
            "大唐不夜城安排在最后一天晚上",
            (3, "", "晚上"),
        ),
    ]:
        t = new(c, city, place, start, end)
        day, clock, period = when
        d = generate(c, t, log, text, expected=[[day, place, clock]])
        checked_publish(c, t, log, d, [(day, place, clock, period)])

    t = new(c, "苏州", "拙政园", "2027-08-31", "2027-09-02")
    old = generate(c, t, log, "31号上午去拙政园", expected=[[1, "拙政园", ""]])
    action(c, t, "preferences", C, preferences=pref(wish="苏州博物馆"))
    assert read(c, t)["draft"]["stale"]
    action(c, t, "publish", code=409, draft_id=old["id"], accept=True)
    assert not read(c, t)["published"]
    log("stale_after_preference", http=409)
    expected = [(1, "拙政园", "", "上午"), (2, "苏州博物馆", "14:15", "")]
    d = generate(
        c,
        t,
        log,
        "31号上午去拙政园，9月1日下午两点一刻去苏州博物馆",
        expected=[list(x[:3]) for x in expected],
    )
    checked_publish(c, t, log, d, expected)


if __name__ == "__main__":
    main(run)
