"""Replay the three third-round input groups on real, disposable local servers."""

from check_request_times import PARK, action, generate, main, publish, read, trip

BEI = "北海公园"
DAY_ONE = "第一天15:00去景山公园，第一天17:00去北海公园"
WINDOW = "第一天上午去北海公园，第二天下午15:00去景山公园"


def two(c, day=1, split=False):
    t = trip(c)
    action(
        c,
        t,
        "material",
        place=BEI,
        kind="用户补充",
        confirmed=True,
        booked=False,
        time="",
        source="合成资料",
        date=t["start" if day == 1 else "end"],
    )
    return t, [[day, BEI, "17:00"], [2 if split else day, PARK, "15:00"]]


def run(c, log):
    assert c.get("/api/health").json()["stop_order"] == "day_time_v1"
    log("group", name="edge")
    for text, day in [
        ("第二天下午，15:00去景山公园", 2),
        ("明天，15:00去景山公园", None),
        ("第二天，15:00去景山公园", 2),
        ("第二天，下午，３：００ 去景山公园", 2),
        ("第二天，3 月 20 日 15:00 去景山公园", None),
        ("第一天下午３：００去景山公园", 1),
    ]:
        t = trip(c)
        if day:
            draft = generate(c, t, log, text, day=day, clock="15:00")
        else:
            generate(
                c, t, log, text, error="第几天" if "明天" in text else "日期不一致"
            )
    publish(c, t, log, draft)
    for text, error in [
        ("改为16:00或17:00", "明确的目标时刻"),
        ("从14:00改为16:00", "原时间"),
        ("把北海公园改为17:00", "地点"),
        ("把景山改为17:00", "地点"),
        ("景山公园不变，改为17:00", "保留所选站点"),
    ]:
        generate(c, t, log, text, selected=PARK, error=error)
    for text, clock in [
        ("改为17:00", "17:00"),
        ("保留首都博物馆预约，把景山公园改为17:00", "17:00"),
        ("从15:00改为16:00", "16:00"),
        ("改为下午５：００", "17:00"),
        ("改为下午，５：００", "17:00"),
    ]:
        generate(c, t, log, text, selected=PARK, clock=clock)
    generate(c, t, log, "把北海公园改为18:00", selected=PARK, error="地点")

    log("group", name="multi")
    split, mixed = two(c, split=True)
    mixed[0][2] = ""
    d = generate(c, split, log, WINDOW, expected=mixed)
    assert (
        "北海公园" in d["explanation"]
        and "上午" in d["explanation"]
        and "待定" in d["explanation"]
    )
    publish(c, split, log, d)
    for text in (
        "第二天下午，15:00去景山公园，17:00去北海公园",
        "第二天15:00去景山公园，第二天17:00去北海公园",
        DAY_ONE,
    ):
        t, expected = two(c, day=1 if text == DAY_ONE else 2)
        d = generate(c, t, log, text, expected=expected)
    publish(c, t, log, d)
    original = [[1, BEI, "17:00"], [1, PARK, "15:00"]]
    changed = [original[0], [1, PARK, "16:00"]]
    generate(c, t, log, "把北海公园改为18:00", selected=PARK, error="地点")
    generate(
        c, t, log, "保留北海公园，把景山公园改到16:00", selected=PARK, expected=changed
    )
    generate(c, t, log, "第一站改为16:00", selected=PARK, expected=changed)
    generate(c, t, log, "第二站改为16:00", selected=PARK, error="序号")
    generate(
        c,
        t,
        log,
        "把景山公园推迟30分钟",
        selected=PARK,
        expected=[original[0], [1, PARK, "15:30"]],
    )
    generate(c, t, log, "把北海公园推迟30分钟", selected=PARK, error="地点")

    log("group", name="order")
    t, expected = two(c)
    publish(c, t, log, generate(c, t, log, DAY_ONE, expected=expected))
    generate(c, t, log, "第一站改为18:00", selected=BEI, error="序号")
    moved = [[1, BEI, "18:00"], original[1]]
    generate(c, t, log, "第二站改为18:00", selected=BEI, expected=moved)

    log("group", name="extra")
    generate(c, t, log, "最后一站改为18:00", selected=BEI, expected=moved)
    generate(c, t, log, "最后一站改为18:00", selected=PARK, error="序号")
    # Moving the original first stop past the second reverses display order at publication.
    d = generate(
        c,
        t,
        log,
        "第一站改为19:00",
        selected=PARK,
        expected=[original[0], [1, PARK, "19:00"]],
    )
    publish(c, t, log, d)
    assert "未核实" not in read(c, t)["published"]["explanation"]
    generate(
        c,
        t,
        log,
        "第一站改为18:00",
        selected=BEI,
        expected=[[1, BEI, "18:00"], [1, PARK, "19:00"]],
    )
    generate(c, split, log, "第一站改为16:00", selected=PARK, error="多天")
    generate(c, split, log, "第一天第一站改为16:00", selected=PARK, error="日期")
    d = generate(
        c,
        split,
        log,
        "第二天第一站改为16:00",
        selected=PARK,
        expected=[mixed[0], [2, PARK, "16:00"]],
    )
    publish(c, split, log, d)
    tied, _ = two(c)
    d = generate(
        c,
        tied,
        log,
        "第一天15:00去景山公园，第一天15:00去北海公园",
        expected=[[1, BEI, "15:00"], original[1]],
    )
    publish(c, tied, log, d)
    generate(c, tied, log, "第一站改为16:00", selected=BEI, error="时间相同")
    generate(c, tied, log, "最后一站改为16:00", selected=PARK, error="时间相同")


if __name__ == "__main__":
    main(run)
