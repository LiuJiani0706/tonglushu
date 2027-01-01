"""Live negative paths and two-device re-planning. All reservations and actors are synthetic."""

from time import sleep, monotonic
from check_request_times import main
from check_platform_http import A, B, join, action, read, pref


def generate(c, t, text, log, expected_error=None):
    old = read(c, t)
    run_id = action(c, t, "generate", mode="real", strategy="city", text=text)["run_id"]
    start = monotonic()
    while monotonic() - start < 250:
        state = read(c, t)
        r = state["runs"][-1]
        assert r["id"] == run_id
        if r["status"] != "running":
            break
        sleep(0.2)
    d = state["draft"]
    log(
        "request",
        city=t["destination"],
        query=text,
        run=run_id,
        planner=r["planner"],
        mode=r["mode"],
        error=r.get("error"),
        expected=expected_error,
        status=r["status"],
        trace=r.get("trace"),
        ranking=r.get("discovery", {}).get("ranked"),
        actual=[
            [i["day"], i["time"], i["place"], i["status"]]
            for i in (d or {}).get("items", [])
        ],
    )
    assert state["published"] == old["published"] and state["history"] == old["history"]
    assert r["mode"] == "real" and r["planner"] == "jiuwenswarm"
    if expected_error:
        assert (
            r["status"] == "failed"
            and expected_error in r["error"]
            and d == old["draft"]
        ), r.get("error")
        return
    assert r["status"] == "succeeded" and d["run_id"] == run_id, (r.get("error"), text)
    assert {
        "city_catalog",
        "planner",
        "inspect_schedule",
        "auditor",
        "jiuwenswarm",
    } <= {e["step"] for e in r["trace"] if e["status"] == "succeeded"}
    return d


def run(c, log):
    def make(city, start, end):
        return (
            c.post(
                "/api/trips",
                headers=A,
                json=dict(
                    name="自动联调",
                    destination=city,
                    person="小满",
                    start=start,
                    end=end,
                ),
            )
            .raise_for_status()
            .json()
        )

    t = make("成都", "2027-03-20", "2027-03-21")
    join(c, t)
    action(c, t, "preferences", A, preferences=pref(interests="熊猫和美食"))
    action(
        c,
        t,
        "preferences",
        B,
        preferences=pref(diet="花生过敏", max_stops=1, avoid="锦里"),
    )
    action(
        c,
        t,
        "material",
        A,
        place="成都博物馆",
        date="2027-03-20",
        time="10:20",
        booked=True,
        confirmed=True,
        source="合成",
    )
    d = generate(c, t, "", log)
    assert len(d["items"]) == 2 and len(d["ideas"]) == 1
    booked, new = d["items"]
    assert (booked["status"], booked["time"], booked["place"], booked["day"]) == (
        "已预订",
        "10:20",
        "成都博物馆",
        1,
    )
    assert new["place"] == "成都大熊猫繁育研究基地" and new["day"] == 2
    assert not d["ideas"][new["id"]].get("food_tip")
    generate(c, t, "必须去锦里", log, "冲突")
    generate(c, t, "第二天下午三点去成都博物馆", log, "指定")
    action(
        c,
        t,
        "preferences",
        B,
        preferences=pref(diet="花生过敏", avoid="熊猫基地和锦里", max_stops=1),
    )
    action(c, t, "publish", draft_id=d["id"], accept=True, code=409)
    changed = generate(c, t, "优先人文建筑，去过宽窄巷子", log)
    assert changed["id"] != d["id"]
    assert len(changed["items"]) == 2
    assert not any(
        v["code"] in ("P01", "P04", "P05") or v.get("food_tip")
        for v in changed["ideas"].values()
    )
    action(c, t, "publish", draft_id=d["id"], accept=True, code=409)
    action(c, t, "publish", draft_id=changed["id"], accept=True)
    s = read(c, t, B)
    assert s["version"] == 1 and s["published"]["items"] == changed["items"]
    assert "10:20 成都博物馆（已预订）" in s["published"]["markdown"]
    log(
        "published",
        city="成都",
        version=s["version"],
        markdown=s["published"]["markdown"],
        stale_blocked=True,
    )
    t = make("上海", "2027-11-16", "2027-11-17")
    generate(c, t, "上海博物馆想看看", log, "馆区")
    generate(c, t, "去上博人民广场馆", log, "时效")
    d = generate(c, t, "想看看文博展览和老建筑，别排东方明珠", log)
    for i in d["items"]:
        code = d["ideas"][i["id"]]["code"]
        assert code not in {"P05", "P12"} and not (i["day"] == 1 and code == "P04")
    action(c, t, "publish", draft_id=d["id"], accept=True)
    md = read(c, t)["published"]["markdown"]
    assert "全员购票" not in md and "SH-P05" not in md
    log("published", city="上海", version=1, markdown=md)
    t = make("厦门", "2027-03-20", "2027-03-21")
    generate(c, t, "只想吃沙茶面", log, "美食灵感")
    d = generate(c, t, "不去鼓浪屿，周边看看海，吃沙茶面", log)
    assert all(v["area"] != "鼓浪屿" for v in d["ideas"].values())
    assert any(v.get("food_tip", {}).get("id") == "XM-F02" for v in d["ideas"].values())
    action(c, t, "publish", draft_id=d["id"], accept=True)
    md = read(c, t)["published"]["markdown"]
    assert "XM-F02" in md
    log("published", city="厦门", version=1, markdown=md)


if __name__ == "__main__":
    main(run)
