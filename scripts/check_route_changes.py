"""Live temporary trips for edits, confirmed transfers, time locks and history integrity."""

from copy import deepcopy
from time import sleep, monotonic
from check_request_times import main
from check_platform_http import A, B, join, action, read, create


def generate(c, t, text, log, strategy="city", **kwargs):
    rid = action(c, t, "generate", mode="real", strategy=strategy, text=text, **kwargs)[
        "run_id"
    ]
    start = monotonic()
    while monotonic() - start < 250:
        state = read(c, t)
        r = state["runs"][-1]
        if r["status"] != "running":
            break
        sleep(0.2)
    d = state["draft"]
    log(
        "request",
        query=text,
        id=rid,
        mode=r["mode"],
        strategy=strategy,
        planner=r["planner"],
        status=r["status"],
        error=r.get("error"),
        trace=r["trace"],
        routing=(d or {}).get("routing"),
        items=(d or {}).get("items"),
    )
    assert r["id"] == rid and r["status"] == "succeeded" and d["run_id"] == rid, (
        text,
        r.get("error"),
    )
    assert r["planner"] == "jiuwenswarm" and r["mode"] == "real"
    assert {"planner", "inspect_schedule", "auditor", "jiuwenswarm"} <= {
        e["step"] for e in r["trace"] if e["status"] == "succeeded"
    }
    return d


def run(c, log):
    date = "2027-03-20"
    t = create(c, date, "2027-03-21")
    join(c, t)
    a = action(
        c,
        t,
        "material",
        A,
        place="故宫博物院",
        time="09:00",
        duration_minutes=180,
        date=date,
        booked=True,
        confirmed=True,
        source="合成",
    )
    b = action(
        c,
        t,
        "material",
        A,
        place="景山公园",
        time="12:10",
        date=date,
        transit_minutes=23,
        from_source_id=a["id"],
        confirmed=True,
        source="合成核实路程",
    )
    d = generate(c, t, "仅优化路线，保留这两站，别再加了", log)
    x, y = d["items"]
    assert x["status"] == "已预订" and x["time"] == "09:00" and y["time"] == "12:10"
    e = d["routing"]["legs"][y["id"]]
    assert e["mode"] == "confirmed" and e["minutes"] == 23 and not e.get("meters")
    assert any(
        v["category"] == "交通时间不足" and "13 分钟" in v["impact"]
        for v in d["findings"]
    )
    bad = deepcopy(d)
    bad["items"][0]["time"] = "09:30"
    action(c, t, "edit", draft_id=d["id"], plan=bad, code=422)
    assert read(c, t)["draft"] == d
    later = deepcopy(d)
    later["items"][1]["day"] = 2
    later["routing"]["legs"][y["id"]]["minutes"] = 1
    action(c, t, "edit", draft_id=d["id"], plan=later)
    changed = read(c, t)["draft"]
    assert not changed["routing"]["legs"] and "从上一站出发" not in changed["markdown"]
    action(c, t, "publish", draft_id=d["id"], accept=True, code=409)
    action(c, t, "publish", draft_id=changed["id"], accept=True)
    saved = read(c, t, B)
    assert saved["version"] == 1 and not saved["published"]["routing"]["legs"]
    log(
        "published",
        case="protected",
        version=1,
        markdown=saved["published"]["markdown"],
        blocked_edit=True,
        old_version_blocked=True,
    )
    t = create(c, date, date)
    for name in ["北海公园", "故宫博物院", "景山公园"]:
        action(
            c, t, "material", A, place=name, date=date, confirmed=True, source="合成"
        )
    d = generate(
        c, t, "这三个地点都保留，步行，优化路线，别绕路", log, strategy="existing"
    )
    assert [i["place"] for i in d["items"]] == ["故宫博物院", "景山公园", "北海公园"]
    assert d["routing"]["days"]["1"]["meters"] == 1258
    action(c, t, "publish", draft_id=d["id"], accept=True)
    v1 = read(c, t)["published"]
    assert "1258 米" in v1["markdown"]
    action(c, t, "restore", version=1)
    restored = read(c, t)["draft"]
    edited = deepcopy(restored)
    edited["items"][1]["status"] = "取消"
    edited["routing"]["legs"] = {}
    action(c, t, "edit", plan=edited, draft_id=restored["id"])
    adjusted = read(c, t)["draft"]
    (only,) = adjusted["routing"]["legs"].values()
    assert only["origin"] == "BJ-P01" and only["destination"] == "BJ-P03"
    assert "1258 米" not in adjusted["markdown"]
    action(c, t, "publish", draft_id=adjusted["id"], accept=True)
    s = read(c, t)
    assert s["version"] == 2 and s["history"][0] == v1
    log(
        "published",
        case="existing",
        version=2,
        first=v1["markdown"],
        markdown=s["published"]["markdown"],
    )
    t = create(c, date, date)
    d = generate(c, t, "先去故宫，再到景山，最后去北海，步行", log)
    copy = deepcopy(d)
    copy["items"][1]["place"] = "新选的集合点"
    copy["routing"]["legs"] = {}
    action(c, t, "edit", plan=copy, draft_id=d["id"])
    edited = read(c, t)["draft"]
    assert len(edited["routing"]["legs"]) == 2 and all(
        "minutes" not in e for e in edited["routing"]["legs"].values()
    )
    assert edited["items"][1]["id"] not in edited["ideas"]
    assert (
        "1258 米" not in edited["markdown"]
        and "缺少匹配的公共地标" in edited["markdown"]
    )
    action(c, t, "publish", draft_id=edited["id"], accept=True)
    log(
        "published",
        case="unknown",
        version=1,
        markdown=read(c, t)["published"]["markdown"],
    )


if __name__ == "__main__":
    main(run)
