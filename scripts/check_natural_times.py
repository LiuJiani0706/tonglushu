"""Live Chinese requests. Each expected day, period and time is supplied by the test."""

import re
from copy import deepcopy
from check_request_times import (
    A,
    B,
    C,
    PARK,
    action,
    generate,
    main,
    publish,
    read,
    trip,
)
from check_stop_order import BEI, two


def parse_export(markdown):
    day = None
    result = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            day = int(re.fullmatch(r"## 第 (\d+) 天", line)[1])
        elif line.startswith("- "):
            assert day is not None
            match = re.fullmatch(
                r"- (\d\d:\d\d|时间待定) (.+?)（[^）]+）(?: · (.+))?", line
            )
            assert match, line
            result.append(
                (
                    day,
                    match[2],
                    "" if match[1] == "时间待定" else match[1],
                    match[3] or "",
                )
            )
    return sorted(result)


def check(plan, expected):
    # Do not use the generated stops to derive the expected export or period.
    actual = [
        (i["day"], i["place"], i["time"], plan.get("periods", {}).get(i["id"], ""))
        for i in plan["items"]
    ]
    assert sorted(actual) == sorted(expected), (actual, expected)
    assert parse_export(plan["markdown"]) == sorted(expected), plan["markdown"]
    assert (
        plan["explanation"] in plan["markdown"] and "请求已纳入" not in plan["markdown"]
    )
    for day, place, clock, period in expected:
        if (
            not clock
            and not plan.get("manually_adjusted")
            and plan["base_version"] == 0
        ):
            assert f"第 {day} 天{period}去{place}，具体时刻待定" in plan["explanation"]


def accept(c, t, log, draft, expected):
    check(draft, expected)
    publish(c, t, log, draft)
    state = read(c, t)
    for plan in [state["published"], state["history"][-1]]:
        check(plan, expected)
    log(
        "verified",
        expected=expected,
        version=state["version"],
        markdown=state["published"]["markdown"],
    )


def run(c, log):
    for text, day, clock, period, first in [
        ("第二天下午去景山公园", 2, "", "下午", None),
        ("第二天下午三点去景山公园", 2, "15:00", "", None),
        ("第二天下午3点去景山公园", 2, "15:00", "", None),
        ("第一天上午去北海公园，第二天下午去景山公园", 2, "", "下午", "上午"),
        ("第一天上午去北海公园，第二天下午3点去景山公园", 2, "15:00", "", "上午"),
        ("第一天上午去北海公园，第二天下午３：００去景山公园", 2, "15:00", "", "上午"),
        ("景山公园，放第二天下午吧", 2, "", "下午", None),
        ("想在 3 月 21 号傍晚去景山公园拍照", 2, "", "傍晚", None),
        ("第２天，下午，３点半到景山公园", 2, "15:30", "", None),
        ("第二天去景山公园", 2, "", "", None),
        ("D2 下午三点钟，去景山公园", 2, "15:00", "", None),
        ("最后一天上午十点一刻去景山公园", 2, "10:15", "", None),
        (
            "第一天上午去北海公园。\n到第二日再去景山公园，下午两点零五分",
            2,
            "14:05",
            "",
            "上午",
        ),
        ("景山公园安排在第二天晚上七点，第一天上午去北海公园", 2, "19:00", "", "上午"),
        ("头一天去景山公园，上午九点", 1, "09:00", "", None),
        ("第二天中午一点去景山公园吃饭", 2, "13:00", "", None),
        ("三月二十一号下午去景山公园", 2, "", "下午", None),
        ("想在21号下午去景山公园散步", 2, "", "下午", None),
        ("二〇二七年三月二十一日下午三点半去景山公园", 2, "15:30", "", None),
        ("Day 2，景山公园安排在下午", 2, "", "下午", None),
        ("第一天上午去北海公园，21号早上八点去景山公园", 2, "08:00", "", "上午"),
        ("第二天去景山公园，下午三点。第一天去北海公园", 2, "15:00", "", ""),
        ("景山公园，第二天下午；北海公园，第一天上午", 2, "", "下午", "上午"),
        ("第二天去景山公园，下午三点。\n第一天上午去北海公园", 2, "15:00", "", "上午"),
        ("第二天中午十二点去景山公园", 2, "12:00", "", None),
        ("第二天凌晨十二点半去景山公园", 2, "00:30", "", None),
    ]:
        t = two(c)[0] if first is not None else trip(c)
        expected = ([(1, BEI, "", first)] if first is not None else []) + [
            (day, PARK, clock, period)
        ]
        draft = generate(c, t, log, text, expected=[list(row[:3]) for row in expected])
        accept(c, t, log, draft, expected)

    t = trip(c)
    for text, hint in [
        ("明天下午去景山公园", "第几天"),
        ("第二天下午三点左右去景山公园", "澄清"),
        ("第二天上午或下午去景山公园", "澄清"),
        ("第二天三点去景山公园", "上午还是下午"),
        ("第二天下午3点到5点去景山公园", "澄清"),
        ("第二天下午三点六十分去景山公园", "无效"),
        ("第二天下午去北海公园", "行程地点"),
        ("第二天上午去景山公园，第二天下午去景山公园", "多条"),
        ("第三天晚上去景山公园", "超出行程"),
        ("第二天下午不去景山公园", "澄清"),
        ("第二天晚上十二点去景山公园", "跨日"),
        ("第二天凌晨十点去景山公园", "矛盾"),
    ]:
        generate(c, t, log, text, error=hint)
    first = generate(
        c, t, log, "改一下，第二天下午三点去景山公园", day=2, clock="15:00"
    )
    generate(c, t, log, "想改成三月二十二号下午去景山公园", error="日期无效")
    accept(c, t, log, first, [(2, PARK, "15:00", "")])
    generate(c, t, log, "改成下午", selected=PARK, error="具体时刻")
    generate(c, t, log, "改到第一天下午四点", selected=PARK, error="日期")
    revised = generate(
        c, t, log, "把景山公园改成下午四点半", selected=PARK, day=2, clock="16:30"
    )
    accept(c, t, log, revised, [(2, PARK, "16:30", "")])
    check(read(c, t)["history"][0], [(2, PARK, "15:00", "")])

    # Two distinct manual paths: correcting an error and accepting a known exception.
    for correct in (True, False):
        t = trip(c, group=True)
        expected = [(1, "首都博物馆", "10:20", ""), (2, PARK, "", "下午")]
        d = generate(
            c,
            t,
            log,
            "保留首都博物馆预约，第二天下午去景山公园",
            expected=[list(i[:3]) for i in expected],
        )
        check(d, expected)
        edited = deepcopy(d)
        edited["items"][1].update(
            day=1 if correct else 2, time="" if correct else "09:00"
        )
        edited["explanation"] = "已排在第二天下午"
        edited["periods"] = {edited["items"][1]["id"]: "凌晨"}
        action(c, t, "edit", draft_id=d["id"], plan=edited)
        show = read(c, t)["draft"]
        assert any("手动安排" in f["category"] for f in show["findings"])
        assert (
            "已排在第二天下午" not in show["markdown"]
            and "凌晨" not in show["markdown"]
        )
        action(c, t, "publish", code=409, draft_id=d["id"], accept=True)
        action(c, t, "publish", code=409, draft_id=show["id"], accept=False)
        assert not read(c, t)["published"]
        if correct:
            action(c, t, "edit", draft_id=show["id"], plan=d)
            show = read(c, t)["draft"]
            assert not any("手动安排" in f["category"] for f in show["findings"])
        else:
            expected[1] = (2, PARK, "09:00", "")
        accept(c, t, log, show, expected)
        for who in (A, B, C):
            check(read(c, t, who)["published"], expected)
        log(
            "manual",
            correction=correct,
            stale_http=409,
            unaccepted_http=409,
            observers=3,
        )

    t = trip(c, group=True)
    generate(c, t, log, "第二天下午去首都博物馆", error="首都博物馆")
    generate(c, t, log, "第一天下午去首都博物馆", error="首都博物馆")


if __name__ == "__main__":
    main(run)
