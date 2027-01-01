"""Live, loopback-only JiuwenSwarm checks for Beijing. These are synthetic user requests."""

from time import monotonic, sleep
from copy import deepcopy
from collections import Counter
import re
from uuid import uuid4
from check_request_times import main
from check_platform_http import A, B, C, create, join, action, read, pref
from backend.beijing_catalog import catalog

HISTORY = {"P01", "P04", "P05", "P08", "P09"}
SLOW = {"P02", "P11", "P12"}
FOOD = {"F01", "F02", "F03", "F04", "F05"}
START = "2027-03-19"
END = "2027-03-21"


def generate(c, t, log, text, error=None):
    before = read(c, t)
    key = uuid4().hex
    data = dict(mode="real", strategy="beijing", allow_preview=True, text=text, key=key)
    run_id = action(c, t, "generate", **data)["run_id"]
    assert action(c, t, "generate", **data)["run_id"] == run_id
    start = monotonic()
    while monotonic() - start < 250:
        after = read(c, t)
        r = after["runs"][-1]
        assert r["id"] == run_id
        if r["status"] != "running":
            break
        sleep(0.2)
    assert (
        r["mode"] == "real"
        and r["planner"] == "jiuwenswarm"
        and r["strategy"] == "beijing"
    )
    plan = after["draft"]
    log(
        "request",
        text=text,
        run=run_id,
        planner=r["planner"],
        mode=r["mode"],
        strategy=r["strategy"],
        status=r["status"],
        trace=r.get("trace", []),
        error=r.get("error"),
        ranked=r.get("discovery", {}).get("ranked"),
        revision=r["catalog_revision"],
        catalog_status=r["catalog_status"],
        actual=[
            [
                i["day"],
                i["place"],
                i["time"],
                plan.get("periods", {}).get(i["id"]),
                plan.get("ideas", {}).get(i["id"], {}).get("code"),
            ]
            for i in (plan or {}).get("items", [])
        ],
    )
    assert (
        after["history"] == before["history"]
        and after["published"] == before["published"]
    )
    assert len(after["runs"]) == len(before["runs"]) + 1
    if error:
        assert (
            r["status"] == "failed" and error in r["error"] and plan == before["draft"]
        ), (text, r.get("error"))
        return
    assert r["status"] == "succeeded" and plan["run_id"] == run_id, (
        text,
        r.get("error"),
    )
    steps = [e["step"] for e in r["trace"] if e["status"] == "succeeded"]
    assert steps[:5] == [
        "beijing_catalog",
        "planner",
        "inspect_schedule",
        "auditor",
        "jiuwenswarm",
    ], steps
    assert any(e.get("tool") == "inspect_schedule" for e in r["trace"])
    known = {i["id"]: i for i in catalog()["places"]}
    assert plan["ideas"] and all(k in known for k in r["discovery"]["ranked"])
    assert len({i["place"] for i in plan["items"]}) == len(plan["items"])
    for item in plan["items"]:
        if item["status"] == "已预订":
            continue
        ref = plan["ideas"][item["id"]]
        key = ref["code"]
        assert (
            ref["status"] == "待审核"
            and known[key]["place"] == item["place"]
            and known[key]["sources"] == ref["sources"]
        )
        if ref["rank"]:
            assert r["discovery"]["ranked"][ref["rank"] - 1] == key
        assert item["status"] == "候选" and not item["source_ids"]
    assert "待核实" in plan["explanation"]
    return plan


def publish(c, t, log, d, roles=(A,)):
    action(c, t, "publish", draft_id=d["id"], accept=False, code=409)
    key = uuid4().hex
    for _ in range(2):
        action(c, t, "publish", draft_id=d["id"], accept=True, key=key)
    for who in roles:
        s = read(c, t, who)
        assert s["version"] == len(s["history"]) == 1 and not s["draft"]
        for p in (s["published"], s["history"][0]):
            assert p["items"] == d["items"] and p["ideas"] == d["ideas"]
            md = p["markdown"]
            assert "待审核" in md
            for i in p["items"]:
                day = md.split(f"## 第 {i['day']} 天\n")[1].split("## 第 ")[0]
                line = f"- {i['time'] or '时间待定'} {i['place']}（{i['status']}）"
                assert line in day
                ref = p["ideas"].get(i["id"])
                if ref:
                    assert ref["sources"][0] in day.split(line, 1)[1].split("\n- ")[0]
    log(
        "published",
        run=d["run_id"],
        roles=len(roles),
        repeats=2,
        version=1,
        markdown=md,
    )


def run(c, log):
    def trip():
        return create(c, START, END)

    t = trip()
    for data, code in [
        (dict(mode="mock", strategy="beijing", text="推荐"), 409),
        (dict(mode="real", strategy="beijing", text="想看历史"), 409),
        (dict(mode="real", strategy="beijing", text="", allow_preview=True), 409),
        (
            dict(
                mode="real",
                strategy="beijing",
                text="逛逛",
                allow_preview=True,
                catalog_revision="obsolete",
            ),
            409,
        ),
        (dict(mode="real", text="没有候选"), 422),
    ]:
        action(c, t, "generate", code=code, **data)
    assert not read(c, t)["runs"]
    log("guard", count=5)
    for text, goals, avoid, cap in [
        (
            "我们三个人去北京玩三天，一个人喜欢历史，一个人喜欢美食，还有一个人不想走太多路，预算每人1500元",
            [HISTORY, FOOD],
            SLOW,
            2,
        ),
        ("爸妈腿脚不好，想看点老建筑，别爬山，也别去长城", [HISTORY], SLOW, 2),
        (
            "北京三日游。想逛博物馆，看看老街，不要故宫。",
            [{"P04", "P08"}, {"P06", "P07", "P10"}],
            {"P01"},
            3,
        ),
        (
            "故宫我去过了，想拍拍照，湖边走走，每天最多两个景点",
            [{"P02", "P06"}, {"P03", "P06"}],
            {"P01"},
            2,
        ),
        ("我不吃肉，想看看园林，餐厅先不安排", [{"P03", "P11"}], FOOD, 3),
        (
            "想在北京 city walk，逛胡同，别排太满，每天就去一站",
            [{"P06", "P07", "P10"}],
            set(),
            1,
        ),
        (
            "带娃轻松游，想找点北京小吃，看看老街",
            [FOOD, {"P06", "P07", "P10"}],
            SLOW,
            2,
        ),
        (
            "有没有适合看京剧、感受戏曲文化的地方？再去逛逛公园",
            [{"P09"}, {"P03", "P02", "P05"}],
            set(),
            3,
        ),
        (
            "只想吃点当地美食，推荐小吃和甜品",
            [FOOD],
            set("P" + str(n).zfill(2) for n in range(1, 13)),
            1,
        ),
        (
            "第二天下午三点去景山公园，其余想逛胡同",
            [{"P02"}, {"P06", "P07", "P10"}],
            set(),
            3,
        ),
        (
            "第二天去景山公园，下午三点。第一天上午去北海公园，别排太满",
            [{"P02"}, {"P03"}],
            set(),
            3,
        ),
        ("第三天傍晚去景山，想拍照，其他你推荐", [{"P02"}], set(), 3),
    ]:
        t = trip()
        d = generate(c, t, log, text)
        codes = {v["code"] for v in d["ideas"].values()}
        assert not codes & avoid and all(codes & g for g in goals), (text, codes)
        daycounts = Counter(i["day"] for i in d["items"])
        assert max(daycounts.values()) <= cap and set(daycounts) == {1, 2, 3}, (
            text,
            daycounts,
        )
        if "下午三点" in text:
            assert any(
                i["place"] == "景山公园" and i["day"] == 2 and i["time"] == "15:00"
                for i in d["items"]
            )
        if "第一天上午" in text:
            assert any(
                i["place"] == "北海公园"
                and i["day"] == 1
                and d["periods"].get(i["id"]) == "上午"
                for i in d["items"]
            )
        if "傍晚" in text:
            assert any(
                i["place"] == "景山公园"
                and i["day"] == 3
                and not i["time"]
                and d["periods"].get(i["id"]) == "傍晚"
                for i in d["items"]
            )
        if "1500" in text:
            assert "预算均待核实" in d["explanation"]
        publish(c, t, log, d)
    t = trip()
    join(c, t, B)
    join(c, t, C)
    action(c, t, "preferences", A, preferences=pref(interests="历史"))
    action(
        c,
        t,
        "preferences",
        B,
        preferences=pref(interests="美食", max_stops=2, avoid="长城"),
    )
    action(
        c,
        t,
        "preferences",
        C,
        preferences=pref(limits="老人少走路", earliest_start="10:00"),
    )
    action(
        c,
        t,
        "material",
        A,
        place="已订展馆",
        date=START,
        time="10:20",
        booked=True,
        confirmed=True,
        source="合成",
    )
    action(
        c,
        t,
        "generate",
        B,
        403,
        mode="real",
        strategy="beijing",
        allow_preview=True,
        text="推荐",
    )
    d = generate(c, t, log, "")
    codes = {v["code"] for v in d["ideas"].values()}
    assert codes & HISTORY and codes & FOOD and not codes & SLOW
    assert any(
        i["place"] == "已订展馆"
        and i["time"] == "10:20"
        and i["status"] == "已预订"
        and i["day"] == 1
        for i in d["items"]
    )
    action(c, t, "publish", C, 403, draft_id=d["id"], accept=True)
    for q, hint in [
        ("想玩两天", "天数"),
        ("第一天去景山，带老人", "冲突"),
        ("第二天下午去已订展馆", "指定"),
        ("第三天下午三点去未加入公园", "地点"),
        ("一定要去尚未收录的馆", "必去"),
    ]:
        generate(c, t, log, q, error=hint)
    action(
        c, t, "preferences", C, preferences=pref(avoid="故宫、长城", limits="少走路")
    )
    action(c, t, "publish", code=409, draft_id=d["id"], accept=True)
    new = generate(c, t, log, "换个方案，先考虑大家的偏好")
    assert all(v["code"] not in SLOW | {"P01"} for v in new["ideas"].values())
    edited = deepcopy(new)
    edited["ideas"] = {}
    edited["items"][-1]["note"] = "同行人确认后再看"
    action(c, t, "edit", draft_id=new["id"], plan=edited)
    updated = read(c, t)["draft"]
    assert updated["ideas"] == new["ideas"]
    publish(c, t, log, updated, (A, B, C))
    action(
        c,
        t,
        "generate",
        code=409,
        mode="real",
        strategy="beijing",
        allow_preview=True,
        text="推荐",
    )
    log("multi", stale=409, unauthorized=403, reevaluate=True)


if __name__ == "__main__":
    import os

    os.environ["TLS_BEIJING_PREVIEW"] = "1"
    main(run, preview=True)
