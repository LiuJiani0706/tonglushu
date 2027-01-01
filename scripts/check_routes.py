"""Live model path, directed cost verification and mutation checks against the stored OSM snapshot."""

from itertools import permutations
import math
import json
from time import sleep, monotonic
from uuid import uuid4
from check_request_times import main
from check_platform_http import A, B, join, action, read, ROOT

points = json.loads((ROOT / "backend/catalog/route_points.json").read_text())["points"]
tables = json.loads((ROOT / "backend/catalog/route_atlas.json").read_text())["tables"]
CASES = [
    [
        (
            "北京",
            "只去北海公园、故宫、景山公园，走路为主，别绕路",
            "foot",
            ["BJ-P01", "BJ-P02", "BJ-P03"],
        ),
        ("上海", "外滩、豫园、南京路步行街。少走路，麻烦帮我排顺", "auto", None),
        (
            "成都",
            "四川博物院、杜甫草堂和浣花溪公园，按距离最短的路线走，全程步行",
            "foot",
            None,
        ),
        ("杭州", "断桥、孤山中山公园、白堤，步行，怎么走顺路", "foot", None),
        ("大理", "只去周城、喜洲古镇，打个车去，想自驾也行", "car", None),
        ("厦门", "只去鼓浪屿和沙坡尾，怎么走", "auto", "乘船"),
    ],
    [
        (
            "北京",
            "步行，先去景山，再去故宫，最后去北海公园",
            "foot",
            ["BJ-P02", "BJ-P01", "BJ-P03"],
        ),
        (
            "上海",
            "先去豫园，再到南京路，最后去外滩，city walk",
            "foot",
            ["SH-P03", "SH-P01", "SH-P02"],
        ),
        ("成都", "先去锦里，再到武侯祠，坐地铁", "transit", "公共交通"),
        ("杭州", "只去白堤、断桥和三潭印月，步行", "foot", "乘船"),
        (
            "大理",
            "先去大理古城，再去崇圣寺，最后去喜洲古镇，打车",
            "car",
            ["DL-P01", "DL-P02", "DL-P04"],
        ),
        ("厦门", "只去日光岩、菽庄花园，徒步", "foot", None),
    ],
    [
        ("北京", "上午9点去故宫，上午10点去景山，步行", "foot", "交通时间不足"),
        ("上海", "只去上海博物馆东馆、东方明珠，叫车", "car", None),
        ("成都", "春熙路和太古里，别坐车，别加别的地方", "foot", None),
        ("杭州", "只走断桥、白堤、西泠印社，路程最短，靠走", "foot", None),
        ("大理", "只去洱海生态廊道、磻溪，骑行", "bike", "骑行"),
        (
            "厦门",
            "先去中山路，接着去沙坡尾，最后去白城沙滩，自驾",
            "car",
            ["XM-P05", "XM-P06", "XM-P10"],
        ),
    ],
]


def solve(c, city, text, mode, expected, log):
    t = (
        c.post(
            "/api/trips",
            headers=A,
            json=dict(
                name="看路线",
                destination=city,
                person="小禾",
                start="2027-03-20",
                end="2027-03-20",
            ),
        )
        .raise_for_status()
        .json()
    )
    join(c, t)
    key = uuid4().hex
    data = dict(mode="real", strategy="city", text=text, key=key)
    rid = action(c, t, "generate", **data)["run_id"]
    assert action(c, t, "generate", **data)["run_id"] == rid
    deadline = monotonic() + 250
    while monotonic() < deadline:
        s = read(c, t)
        r = s["runs"][-1]
        if r["status"] != "running":
            break
        sleep(0.2)
    d = s["draft"]
    log(
        "request",
        city=city,
        query=text,
        id=rid,
        mode=r["mode"],
        planner=r["planner"],
        status=r["status"],
        error=r.get("error"),
        trace=r["trace"],
        ranking=r.get("discovery", {}).get("ranked"),
        routing=(d or {}).get("routing"),
        items=(d or {}).get("items"),
        findings=[f["category"] for f in (d or {}).get("findings", [])],
    )
    assert (
        r["id"] == rid
        and r["status"] == "succeeded"
        and r["mode"] == "real"
        and r["planner"] == "jiuwenswarm"
    ), (text, r.get("error"))
    assert [v["step"] for v in r["trace"] if v["status"] == "succeeded"][:5] == [
        "city_catalog",
        "planner",
        "inspect_schedule",
        "auditor",
        "jiuwenswarm",
    ]
    route = d["routing"]
    items = d["items"]
    keys = [d["ideas"][i["id"]]["seed_id"] for i in items]
    assert (
        len(items) >= 2
        and len(route["legs"]) == len(items) - 1
        and route["mode"] == mode
    ), (text, route)
    for i, (before, after) in enumerate(zip(items, items[1:])):
        e = route["legs"][after["id"]]
        assert e["from_id"] == before["id"] and e["date"] == "2027-03-20"
        if e.get("reason"):
            continue
        row = tables[keys[i][:2] + "/" + e["mode"]]
        assert (
            e["at"] == row["at"]
            and [e["meters"], e["seconds"], e["start_gap"], e["end_gap"]]
            == row["legs"][keys[i] + ">" + keys[i + 1]]
        )
        assert e["minutes"] == math.ceil(e["seconds"] / 60)
    if isinstance(expected, list):
        assert keys == expected, (text, keys, expected)
    elif expected == "交通时间不足":
        assert [i["time"] for i in items] == ["09:00", "10:00"]
        assert any(
            f["category"] == expected and f["status"] == "待处理" for f in d["findings"]
        )
    elif expected:
        assert any(
            expected in edge.get("reason", "") and "minutes" not in edge
            for edge in route["legs"].values()
        )
    else:
        assert not route["days"]["1"]["missing"]
        if mode in ("car", "foot"):
            matrix = tables[keys[0][:2] + "/" + mode]["legs"]

            def cost(seq):
                return sum(
                    matrix[a + ">" + b][0 if route["priority"] == "distance" else 1]
                    for a, b in zip(seq, seq[1:])
                )

            assert cost(keys) == min(map(cost, permutations(keys))), (text, keys)
    action(c, t, "publish", draft_id=d["id"], accept=False, code=409)
    action(c, t, "publish", who=B, draft_id=d["id"], accept=True, code=403)
    pub = uuid4().hex
    for _ in range(2):
        action(c, t, "publish", draft_id=d["id"], accept=True, key=pub)
    state = read(c, t, B)
    assert state["version"] == 1 and len(state["history"]) == 1
    md = state["published"]["markdown"]
    assert md == d["markdown"] and state["published"]["routing"] == route
    assert md.count("从上一站出发") == len(items) - 1
    for e in route["legs"].values():
        assert (
            e["reason"] if "reason" in e else f"{e['meters']} 米 · {e['minutes']} 分钟"
        ) in md
    log("published", id=rid, city=city, version=1, keys=keys, markdown=md)
    print("PASS", city, text, flush=True)


def suite():
    i = 0

    def run(c, log):
        nonlocal i
        for case in CASES[i % 3]:
            solve(c, *case, log)
        i += 1

    return run


if __name__ == "__main__":
    main(suite())
