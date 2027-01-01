"""Real services and model. All data below are fictional."""

from check_request_times import main
from check_route_changes import generate as real_generate
from check_platform_http import A, B, join, action, read, create


def generate(c, t, *args, **kwargs):
    try:
        return real_generate(c, t, *args, **kwargs)
    except AssertionError:
        print([i["stage"] for i in read(c, t)["runs"][-1]["stages"]])
        raise


def seed(c, log):
    t = create(c, "2031-04-04", "2031-04-05")
    join(c, t)
    for name, clock, duration, locked in [
        ("故宫博物院", "09:00", 180, True),
        ("景山公园", "12:30", 45, False),
        ("北海公园", "13:30", 60, False),
        ("晚餐", "18:00", 60, True),
    ]:
        action(
            c,
            t,
            "material",
            place=name,
            time=clock,
            duration_minutes=duration,
            date=t["start"],
            confirmed=True,
            booked=locked,
            source="测试资料",
        )
    d = generate(c, t, "四站全部保留，不要改时间，步行", log, strategy="existing")
    assert [i["time"] for i in d["items"]] == ["09:00", "12:30", "13:30", "18:00"]
    action(c, t, "publish", draft_id=d["id"], accept=True)
    return read(c, t)


def publish(c, t, d, log, case):
    prev = read(c, t, B)
    assert prev["published"] == t["published"] and prev["draft"]["id"] == d["id"]
    assert prev["published"]["items"][-1] == d["items"][-1]
    action(c, t, "publish", B, 403, draft_id=d["id"], accept=True)
    action(c, t, "publish", draft_id=d["id"], accept=True)
    after = read(c, t, B)
    assert after["version"] == t["version"] + 1 and not after["draft"]
    p = after["published"]
    assert p["items"] == d["items"] and after["history"][-2] == t["published"]
    assert all(i["time"] + " " + i["place"] in p["markdown"] for i in p["items"])
    log(
        "published",
        case=case,
        version=p["version"],
        markdown=p["markdown"],
        changes=p["changes"],
    )
    return read(c, t)


def run(c, log):
    t = seed(c, log)
    x, y, z, dinner = t["published"]["items"]
    b = dict(
        version=1,
        item_id=x["id"],
        source_id=x["source_ids"][0],
        change="move",
        confirmed=True,
        basis="已核对改签凭证",
        date=t["start"],
        time="10:00",
    )
    action(c, t, "remind", B, version=1, item_id=x["id"], lead_minutes=30)
    action(c, t, "booking_change", B, 403, **b)
    action(c, t, "booking_change", **b)
    draft = read(c, t, B)["draft"]
    assert read(c, t, B)["reminders"][0]["status"] == "cancelled"
    assert draft["items"][0]["time"] == "10:00"
    assert any(v["category"] == "活动重叠" for v in draft["findings"])
    d = generate(
        c,
        t,
        "按新预约顺延后面的行程，晚餐别动",
        log,
        strategy="dynamic",
        version=1,
        target_item_id=x["id"],
        draft_id=draft["id"],
    )
    assert [i["time"] for i in d["items"]] == ["10:00", "13:04", "14:03", "18:00"], d[
        "items"
    ]
    action(c, t, "publish", code=409, draft_id=draft["id"], accept=True)
    t = publish(c, t, d, log, "rebook")
    action(c, t, "restore", version=1, code=409)
    for text, expected in [
        ("路上堵车了，往后推半小时，晚餐不动", "13:34"),
        ("提前一刻钟", "13:19"),
        ("改到下午两点", "14:00"),
        ("推迟二十分钟，后面顺延", "14:20"),
        ("这站不去了，保留晚餐", None),
    ]:
        d = generate(
            c,
            t,
            text,
            log,
            strategy="dynamic",
            version=t["version"],
            target_item_id=y["id"],
        )
        current = next((i["time"] for i in d["items"] if i["id"] == y["id"]), None)
        assert current == expected, (text, current)
        assert d["items"][0] == t["published"]["items"][0]
        t = publish(c, t, d, log, text)
    action(
        c,
        t,
        "booking_change",
        **dict(
            b,
            version=t["version"],
            source_id=t["published"]["items"][0]["source_ids"][0],
            change="cancel",
            date="",
            time="",
            basis="已核实取消通知",
        )
    )
    d = read(c, t)["draft"]
    assert [i["place"] for i in d["items"]] == ["北海公园", "晚餐"]
    t = publish(c, t, d, log, "cancel")
    action(c, t, "restore", version=t["version"] - 1, code=409)
    test_rest(c, log)


def test_rest(c, log):
    from time import monotonic, sleep

    t = create(c, "2031-04-04", "2031-04-05")
    join(c, t)
    for place, clock, stay, fixed in [
        ("景山公园", "08:00", 45, False),
        ("故宫博物院", "09:30", 180, True),
        ("晚餐", "18:00", 60, True),
    ]:
        action(
            c,
            t,
            "material",
            place=place,
            time=clock,
            duration_minutes=stay,
            date=t["start"],
            confirmed=True,
            booked=fixed,
            source="测试资料",
        )
    d = generate(c, t, "保留全部地点和时刻，步行", log, strategy="existing")
    action(c, t, "publish", draft_id=d["id"], accept=True)
    t = read(c, t)
    morning, museum, dinner = t["published"]["items"]
    action(
        c,
        t,
        "booking_change",
        version=1,
        item_id=museum["id"],
        source_id=museum["source_ids"][0],
        change="move",
        confirmed=True,
        basis="已核实新票面",
        date=t["start"],
        time="14:00",
    )
    old = read(c, t)["draft"]
    query = "故宫的票改到下午了，上午想多睡一会儿，晚上订好的餐厅别动"
    d = generate(
        c,
        t,
        query,
        log,
        strategy="dynamic",
        version=1,
        draft_id=old["id"],
        target_item_id=morning["id"],
    )
    assert [i["time"] for i in d["items"]] == ["10:30", "14:00", "18:00"]
    t = publish(c, t, d, log, "rest")
    for item, q in [
        (museum, "推迟二十分钟"),
        (morning, "这站不要取消"),
        (morning, "提前半小时还是推迟半小时？"),
    ]:
        rid = action(
            c,
            t,
            "generate",
            mode="real",
            strategy="dynamic",
            version=2,
            target_item_id=item["id"],
            text=q,
        )["run_id"]
        end = monotonic() + 240
        while monotonic() < end:
            s = read(c, t)
            r = s["runs"][-1]
            if r["status"] != "running":
                break
            sleep(0.3)
        assert (
            r["id"] == rid and r["status"] == "failed" and r["error"] and not s["draft"]
        )
        assert s["published"] == t["published"] and s["version"] == 2
        assert any(
            e["step"] == "request_time" and e["status"] == "failed" for e in r["trace"]
        ), r["error"]
        log("refused", query=q, id=rid, error=r["error"], kept_version=s["version"])


if __name__ == "__main__":
    main(run)
