"""Offline invariants for the shipped OSRM extract. Agent/browser tests live in scripts/."""

from copy import deepcopy
from itertools import permutations
import math
import json
import pytest

from backend import routing as rt, beijing
from backend.domain import recheck, plan_markdown
from backend.request_times import TimeRequestError
from test_cities import setup_case


def payload(city, text):
    t, r, ctx = setup_case(city, text, last="2027-03-20")
    return t, beijing.assemble(t, r, ctx, list(ctx["menu"]))


@pytest.mark.parametrize(
    "text,expected",
    [
        ("只想走路为主，别打车", "foot"),
        ("全程步行吧", "foot"),
        ("city walk", "foot"),
        ("步行去逛街，远了再打车", "auto"),
        ("自驾少绕路", "car"),
        ("我想打个车", "car"),
        ("不想打车，步行吧", "foot"),
        ("打车，算了，改成步行", "foot"),
        ("先步行，还是叫车", "car"),
        ("不要坐地铁，打的过去", "car"),
        ("公交或地铁", "transit"),
        ("骑车去洱海", "bike"),
        ("南京路步行街看夜景", "auto"),
        ("不想走回头路", "auto"),
        ("都行，你定", "auto"),
        ("不坐车，全程靠走", "foot"),
        ("带轮椅，少走路", "auto"),
    ],
)
def test_transport_intent(text, expected):
    assert rt.options(text)["mode"] == expected


def test_transport_selection():
    assert rt.options("一起去逛街，想步行", "car")["mode"] == "car"
    with pytest.raises(TimeRequestError):
        rt.options("", ["foot"])
    with pytest.raises(TimeRequestError):
        rt.options("", "airplane")
    assert rt.options("", "auto", "腿脚不好")["low_walk"]
    assert rt.options("不想走回头路")["priority"] == "distance"


def test_atlas_inventory_and_directed_edges():
    points, tables = rt.atlas()
    seed = json.loads((rt.DIR / "cities.json").read_text())["places"]
    assert {
        v["id"]: v["place"] for v in seed if v["kind"] in {"place", "restaurant"}
    } == {k: v["place"] for k, v in points.items()}
    assert len(tables) == 12 and len(points) == 77
    assert sum(len(t["legs"]) for t in tables.values()) == 1504
    for name, table in tables.items():
        prefix, mode = name.split("/")
        for pair, values in table["legs"].items():
            a, b = pair.split(">")
            assert a != b and a[:2] == b[:2] == prefix
            e = rt.connection(a, b, rt.options("", mode))
            assert [
                e[k] for k in ("meters", "seconds", "start_gap", "end_gap")
            ] == values
            assert e["minutes"] == math.ceil(values[1] / 60) > 0
            assert e["at"] == table["at"]
            assert min(values) >= 0 and values[0] > 0
            assert not ({a, b} & rt.ISLAND) or (mode == "foot" and {a, b} <= rt.ISLAND)
            assert "HZ-P05" not in (a, b)


def test_direction_and_access():
    a, b = "BJ-P01", "BJ-P02"
    foot = rt.options("散步", "foot")
    x = rt.connection(a, b, foot)
    y = rt.connection(b, a, foot)
    assert (x["meters"], x["minutes"], x["start_label"]) == (231, 4, "神武门")
    assert (y["meters"], y["minutes"], y["end_label"]) == (1359, 19, "午门")
    assert "minutes" not in rt.connection(b, a, rt.options("坐车"))
    assert rt.connection("SH-P02", "SH-P03", foot)["start_gap"] == 191


@pytest.mark.parametrize(
    "a,b,text,reason",
    [
        ("XM-P01", "XM-P06", "全程步行", "乘船"),
        ("XM-P07", "XM-P02", "自驾", "乘船"),
        ("HZ-P01", "HZ-P05", "坐车", "乘船"),
        ("XM-P02", "XM-P03", "坐车", "岛内"),
        ("BJ-P01", "BJ-P02", "坐地铁", "公共交通"),
        ("BJ-P01", "BJ-P02", "骑车", "骑行"),
        ("BJ-P01", "SH-P01", "", "公共地标"),
        ("SH-P02", "SH-P02", "", "同一地标"),
        (None, "BJ-P01", "走路为主", "公共地标"),
        ("BJ-P01", "BJ-P12", "徒步", "缺少可靠"),
    ],
)
def test_unknown_never_zero(a, b, text, reason):
    edge = rt.connection(a, b, rt.options(text))
    assert reason in edge["reason"] and "minutes" not in edge and "meters" not in edge


@pytest.mark.parametrize(
    "name,city,expected",
    [
        ("故宫", "北京", "BJ-P01"),
        ("景山公园", "北京市", "BJ-P02"),
        ("全聚德", "北京", None),
        ("故宫", "上海", None),
        ("故宫附近的酒店", "北京", None),
        ("上海博物馆", "上海", None),
        ("上海博物馆东馆", "上海", "SH-P04"),
    ],
)
def test_public_reference_only(name, city, expected):
    assert rt.key_for(dict(place=name), city) == expected
    assert rt.key_for(dict(place=name, lat=1, lng=2), city) is None


@pytest.mark.parametrize("mode", ["foot", "car", "auto"])
def test_enumerated_cost_matches_minimum(mode):
    keys = ["CD-P05", "CD-P06", "CD-P07", "CD-P08", "CD-P09"]
    rows = [dict(id=k, place=k, time="", status="候选") for k in keys]
    opt = rt.options("", mode)

    def cost(seq):
        legs = [rt.connection(a, b, opt) for a, b in zip(seq, seq[1:])]
        return (
            sum(
                v["seconds"] + (480 if mode == "auto" and v["mode"] == "car" else 0)
                for v in legs
            ),
            sum(v["meters"] for v in legs),
        )

    result, _ = rt.order_day(rows, keys, opt, "", set(), set())
    assert cost([i["id"] for i in result]) == min(map(cost, permutations(keys)))
    rows[0].update(time="10:30", status="已预订")
    result, _ = rt.order_day(rows, keys, opt, "", set(), set())
    assert result[0] == rows[0]
    assert cost([i["id"] for i in result]) == min(
        cost((keys[0], *other)) for other in permutations(keys[1:])
    )
    assert rt.order_day(rows, keys, opt, "", set(), {keys[-1]})[0] == rows


def test_night_and_order():
    _, p = payload("上海", "逛南京路步行街、豫园，外滩看夜景，爸妈想少走点路")
    last = p["items"][-1]
    assert last["place"] == "外滩" and p["ideas"][last["id"]]["slot"] == "晚上"
    assert p["routing"]["mode"] == "auto" and p["routing"]["low_walk"]
    assert all(v["mode"] == "car" for v in p["routing"]["legs"].values())
    _, p = payload("北京", "只去北海、故宫、景山，不想走回头路，全程步行")
    assert [i["place"] for i in p["items"]] == ["故宫博物院", "景山公园", "北海公园"]
    assert p["routing"]["days"]["1"]["meters"] == 1258
    _, p = payload("北京", "先去景山，再去故宫，最后去北海公园，步行")
    assert [i["place"] for i in p["items"]] == ["景山公园", "故宫博物院", "北海公园"]
    assert p["routing"]["days"]["1"]["meters"] == 2448


def test_short_gap_and_accepted_warning_in_export():
    t, p = payload("北京", "上午9点去故宫，上午10点去景山，步行")
    recheck(p, t)
    (issue,) = [f for f in p["findings"] if f["category"] == "交通时间不足"]
    assert issue["status"] == "待处理" and "124 分钟" in issue["impact"]
    issue["status"] = "明确接受"
    md = plan_markdown(p)
    assert "124 分钟" in md and "231 米 · 4 分钟" in md and rt.CREDIT in md
    p["items"][-1]["time"] = "13:00"
    recheck(p, t)
    assert "交通时间不足" not in plan_markdown(p)


def test_cancel_or_change_and_recalculate():
    t, p = payload("北京", "只去北海、故宫、景山，步行")
    initial = deepcopy(p)
    first, mid, last = p["items"]
    mid["status"] = "取消"
    route = rt.describe(p, t, rt.options("步行"))
    assert list(route["legs"]) == [last["id"]]
    assert route["legs"][last["id"]]["from_id"] == first["id"]
    last["day"] = 2
    assert not rt.describe(p, t, rt.options("步行"))["legs"]
    last.update(day=1, place="临时集合点")
    route = rt.describe(p, t, rt.options("步行"))
    assert route["days"]["1"]["missing"] == 1
    assert "待核实" in rt.summary(route["days"]["1"])
    assert initial["routing"]["days"]["1"]["meters"] == 1258


def test_missing_snapshot_is_not_a_straight_line_estimate(monkeypatch, tmp_path):
    rt.atlas.cache_clear()
    try:
        monkeypatch.setattr(rt, "DIR", tmp_path)
        assert "reason" in rt.connection("CD-P03", "CD-P04", rt.options("步行"))
    finally:
        rt.atlas.cache_clear()
