"""Live JiuwenSwarm, isolated storage. Compare each result with the raw project snapshot."""

import json
from time import sleep, monotonic
from uuid import uuid4
from check_request_times import main
from check_platform_http import ROOT, A, B, action, read, join

SOURCE = json.loads((ROOT / "backend/catalog/cities.json").read_text())["places"]
ROWS = {r["id"]: r for r in SOURCE}
CASES = [
    [
        ("北京", "带爸妈，别去长城，历史建筑和烤鸭都想试试", "P12", "F02"),
        ("上海", "想看江边夜景，逛老街，来点生煎，不要东方明珠", "P12", "F02"),
        ("成都", "想去看滚滚，顺便试一下龙抄手，不去宽窄巷子", "P05", "P01"),
        ("杭州", "在湖边散散步，想吃片儿川，灵隐去过了", "P09", "F03"),
        ("大理", "看看古建筑、体验扎染，还想尝尝烤乳扇，不去巍山", "P11", "F01"),
        ("厦门", "海边散散步，想尝沙茶面，避开日光岩", "P02", "F02"),
    ],
    [
        ("北京", "故宫就别去了，第二天下午三点去景山，想看湖景", "P01", "P02"),
        ("上海", "第二天下午３：００看外滩，想拍照，别排豫园", "P03", "P02"),
        ("成都", "第二天下午3点到锦里，喜欢历史，别安排青羊宫", "P09", "P04"),
        ("杭州", "第二天15:00到断桥。想逛园林，不去西溪湿地", "P06", "P01"),
        ("大理", "第二天15点去喜洲古镇，想看老街，不去沙溪", "P10", "P04"),
        ("厦门", "第二天下午三点去沙坡尾，逛街，不爬山", "P02", "P06"),
    ],
    [
        ("北京", "轻松玩两天，不去长城，想吃小吃但花生过敏，每天最多一站", "P12", None),
        ("上海", "我俩喜欢建筑，东方明珠去过了，吃素。一天就去一个地方", "P12", None),
        (
            "成都",
            "和朋友慢慢玩，喜欢历史和美食，不吃辣，每天只去一站，锦里不去",
            "P04",
            None,
        ),
        (
            "杭州",
            "一天最多一个景点，河坊街不去，湖边拍照，想吃小吃但有忌口",
            "P07",
            None,
        ),
        ("大理", "逛古城，喜欢美食但对牛奶过敏。每天就去一站，避开周城", "P05", None),
        ("厦门", "看海和美食，海鲜过敏，不去厦门大学，最多一个地方一天", "P07", None),
    ],
]


def round_case(c, log, city, text, no, expected, n):
    t = (
        c.post(
            "/api/trips",
            headers=A,
            json=dict(
                name=city + "一起玩",
                destination=city + ("市" if n == 2 else ""),
                person="小禾",
                start="2027-03-20",
                end="2027-03-21",
            ),
        )
        .raise_for_status()
        .json()
    )
    join(c, t)
    strategy = "beijing" if city == "北京" else "city"
    data = dict(mode="real", strategy=strategy, text=text, key=uuid4().hex)
    action(c, t, "generate", who=B, code=403, **data)
    action(
        c,
        t,
        "generate",
        code=409,
        **dict(data, key=uuid4().hex, catalog_revision="obsolete"),
    )
    rid = action(c, t, "generate", **data)["run_id"]
    assert action(c, t, "generate", **data)["run_id"] == rid
    until = monotonic() + 250
    while monotonic() < until:
        state = read(c, t)
        r = state["runs"][-1]
        if r["status"] != "running":
            break
        sleep(0.25)
    draft = state["draft"]
    log(
        "request",
        city=city,
        run=rid,
        query=text,
        mode=r["mode"],
        planner=r["planner"],
        strategy=r["strategy"],
        status=r["status"],
        error=r.get("error"),
        trace=r.get("trace"),
        revision=r["catalog_revision"],
        ranking=r.get("discovery", {}).get("ranked"),
        catalog_matches=r.get("discovery", {}).get("catalog_matches"),
        actual=[
            [i["day"], i["time"], i["place"]] for i in (draft or {}).get("items", [])
        ],
    )
    assert len(state["runs"]) == 1 and not state["published"] and not state["history"]
    assert r["id"] == rid and r["status"] == "succeeded" and draft["run_id"] == rid, (
        text,
        r.get("error"),
    )
    assert (
        r["planner"] == "jiuwenswarm"
        and r["mode"] == "real"
        and r["catalog_status"] == "已启用"
    )
    steps = [e["step"] for e in r["trace"] if e["status"] == "succeeded"]
    assert steps[:5] == [
        strategy + "_catalog",
        "planner",
        "inspect_schedule",
        "auditor",
        "jiuwenswarm",
    ], steps
    assert any(e.get("tool") == "inspect_schedule" for e in r["trace"])
    items = draft["items"]
    assert len(set(i["place"] for i in items)) == len(items)
    assert {i["day"] for i in items} == {1, 2}, (text, items)
    codes = set()
    for i in items:
        ref = draft["ideas"][i["id"]]
        row = ROWS[ref["seed_id"]]
        assert row["kind"] in {"place", "restaurant"} and i["place"] == row["place"]
        assert row["city"] == ref["city"] == city and i["status"] == "候选"
        assert (
            ref["sources"] == row["sources"]
            and ref["summary_only"] == row["summary_only"]
        )
        assert ref["code"] != no and ref["status"] == "已启用"
        assert ref["fact"] == row["fact"] and ref["advice"] == row["advice"]
        if ref["rank"] == 0 and not i["time"]:
            assert ref["code"] in r["discovery"]["catalog_matches"]
        if ref["rank"]:
            assert r["discovery"]["ranked"][ref["rank"] - 1] == ref["code"]
        codes.add(ref["code"])
        if tip := ref.get("food_tip"):
            hint = ROWS[tip["id"]]
            assert (
                hint["kind"] == "food_hint"
                and hint["city"] == city
                and hint["place"] == tip["place"]
            )
            assert hint["sources"] == tip["sources"]
            codes.add(tip["id"][3:])
        if n == 1 and ref["code"] == expected:
            assert (i["day"], i["time"]) == (2, "15:00")
    if "夜景" in text:
        night = next(i for i in items if i["place"] == "外滩")
        assert draft["ideas"][night["id"]]["slot"] == "晚上"
        assert night == [i for i in items if i["day"] == night["day"]][-1]
    if n == 2:
        assert len(items) == 2 and not any(k.startswith("F") for k in codes)
    else:
        assert expected in codes, (text, codes, expected)
    action(c, t, "publish", draft_id=draft["id"], accept=False, code=409)
    action(c, t, "publish", who=B, draft_id=draft["id"], accept=True, code=403)
    key = uuid4().hex
    for _ in range(2):
        action(c, t, "publish", draft_id=draft["id"], accept=True, key=key)
    for role in [A, B]:
        s = read(c, t, role)
        assert s["version"] == len(s["history"]) == 1 and not s["draft"]
        for p in (s["published"], s["history"][0]):
            assert p["items"] == items and p["ideas"] == draft["ideas"]
            md = p["markdown"]
            assert city + "资料库" in md and "待审核" not in md
            for i in items:
                ref = p["ideas"][i["id"]]
                block = md.split(f"## 第 {i['day']} 天\n")[1].split("## 第 ")[0]
                line = f"- {i['time'] or '时间待定'} {i['place']}（候选）"
                part = block.split(line, 1)[1].split("\n- ")[0]
                assert ref["seed_id"] in part and all(s in part for s in ref["sources"])
                if tip := ref.get("food_tip"):
                    assert (
                        "美食灵感" in part
                        and tip["id"] in part
                        and tip["sources"][0] in part
                    )
    log("published", run=rid, city=city, roles=2, repeats=2, version=1, markdown=md)
    print("PASS", city, text, flush=True)


def suite():
    i = 0

    def run(c, log):
        nonlocal i
        for args in CASES[i % 3]:
            round_case(c, log, *args, i % 3)
        i += 1

    return run


if __name__ == "__main__":
    main(suite())
