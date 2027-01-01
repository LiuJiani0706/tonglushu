"""Source contracts and scheduling logic. Does not stand in for live model tests."""

from copy import deepcopy
import json

import pytest

from backend import beijing as planner, beijing_catalog as db, city_catalog as data
from backend.request_times import TimeRequestError
from test_beijing import trip
from test_api import A, action, read


@pytest.fixture(autouse=True)
def active(monkeypatch):
    for key in ["TLS_BEIJING_REVIEW", "TLS_BEIJING_PREVIEW"]:
        monkeypatch.delenv(key, raising=False)


def setup_case(city, text, first="2027-03-20", last="2027-03-21", prefs=None):
    t = dict(trip(prefs), destination=city, start=first, end=last)
    r = dict(
        request=text, **planner.admission(t, {"strategy": "city"}, "jiuwenswarm", text)
    )
    ctx = planner.build_context(t, r, lambda *a, **kw: None)
    return t, r, ctx


@pytest.mark.parametrize("city", data.CITIES)
def test_snapshot(city):
    records = [
        r for r in json.loads(data.SOURCE.read_text())["places"] if r["city"] == city
    ]
    c = db.catalog(city + "市")
    assert len(records) == 21
    assert len(c["places"]) == (17 if city == "北京" else 12)
    assert len(c["food"]) == (0 if city == "北京" else 5)
    assert len(c["routes"]) == 4
    assert c["status"] == "已启用" and c["checked_on"] == "2027-01-01"
    by_id = {
        r.get("seed_id", r["id"]): r for r in c["places"] + c["food"] + c["routes"]
    }
    assert len(by_id) == len(records)
    for r in records:
        local = by_id[r["id"]]
        assert r["id"].startswith(data.CITIES[city] + "-")
        for field in (
            "city",
            "place",
            "kind",
            "area",
            "sources",
            "summary_only",
            "check",
            "fact",
            "advice",
        ):
            assert r[field] == local[field]
    t, r, ctx = setup_case(city, "想放松一下，尝点美食")
    assert ctx["routes"]
    assert all(
        len(set(seq)) == len(seq) and set(seq) <= ctx["menu"].keys()
        for seq in ctx["routes"]
    )
    assert city + "旅行" in planner.ranking_prompt(t, r, ctx)
    assert all(v["kind"] in {"place", "restaurant"} for v in ctx["menu"].values())
    for bad in ["R01", "SH-P02", "P98"]:
        with pytest.raises(TimeRequestError):
            planner.assemble(t, r, ctx, [bad])


@pytest.mark.parametrize(
    "change", ["foreign", "unsafe", "missing", "duplicate", "timestamps"]
)
def test_invalid_data_does_not_fall_back(tmp_path, monkeypatch, change):
    file = tmp_path / "test.json"
    d = json.loads(data.SOURCE.read_text())
    row = next(r for r in d["places"] if r["id"] == "SH-P05")
    if change == "foreign":
        row["id"] = "BJ-P05"
    if change == "unsafe":
        row["sources"][0] = "javascript:void(0)"
    if change == "missing":
        row["summary_only"].pop()
    if change == "duplicate":
        d["places"].append(row)
    if change == "timestamps":
        row["valid_to"] = "2000-01-01"
    file.write_text(json.dumps(d))
    monkeypatch.setattr(data, "SOURCE", file)
    assert db.info("上海")["status"] == "不可用"
    assert db.info("北京")["status"] == "已启用"


@pytest.mark.parametrize(
    "when,available",
    [
        ("2026-07-08", False),
        ("2026-07-09", True),
        ("2027-11-14", True),
        ("2027-11-15", False),
        ("", False),
    ],
)
def test_special_exhibit(when, available):
    t, r, ctx = setup_case("上海", "逛博物馆和老街", when, when)
    assert ("P05" in ctx["menu"]) == available
    if not available:
        with pytest.raises(TimeRequestError, match="时效"):
            setup_case("上海", "想看上博人民广场馆", when, when)


@pytest.mark.parametrize(
    "city,day,code", [("上海", "2027-03-23", "P04"), ("北京", "2027-03-22", "P01")]
)
def test_closed(city, day, code):
    t, r, ctx = setup_case(city, "想去博物馆，慢慢来", day, day)
    p = planner.assemble(t, r, ctx, [code, "P02"])
    assert code not in {i["code"] for i in p["ideas"].values()}


@pytest.mark.parametrize(
    "city,text,match",
    [
        ("上海", "想去上海博物馆", "馆区"),
        ("大理", "只想吃当地菜", "美食灵感"),
        ("北京", "乳制品过敏，只推荐餐厅", "饮食限制"),
        ("南京", "随便逛", "目的地"),
        ("成都", "一定要去未知美术馆", "必去"),
        ("上海", "想去上博东馆，不去博物馆", "冲突"),
    ],
)
def test_clarify(city, text, match):
    with pytest.raises(TimeRequestError, match=match):
        setup_case(city, text)


@pytest.mark.parametrize(
    "city,text,excluded",
    [
        ("厦门", "不去鼓浪屿，想逛街", {"P01", "P02", "P03", "P04"}),
        ("厦门", "菽庄花园我去过了，别的地方都行", {"P03", "P04"}),
        ("杭州", "不想去西湖，逛运河", {"P01", "P02", "P03", "P04", "P05"}),
        ("大理", "洱海去过了，想逛古城", {"P07", "P08"}),
        ("成都", "别去宽窄巷子和春熙路，想看熊猫", {"P05", "P11"}),
        ("上海", "不要博物馆，看看老建筑", {"P04", "P05"}),
    ],
)
def test_avoid(city, text, excluded):
    _, _, ctx = setup_case(city, text)
    assert excluded.isdisjoint(ctx["menu"]) and not ctx["items"]


@pytest.mark.parametrize(
    "city,text,code,anchor",
    [
        ("上海", "上博（东馆），第二天下午三点", "P04", "上海博物馆东馆"),
        ("厦门", "第二天下午三点去厦大", "P07", "厦门大学思明校区"),
        ("厦门", "第二天下午三点去鼓浪屿钢琴博物馆", "P04", "鼓浪屿钢琴博物馆"),
        ("成都", "周末两天，第二天15:00到武侯祠", "P03", "成都武侯祠博物馆"),
    ],
)
def test_alias(city, text, code, anchor):
    t, r, ctx = setup_case(city, text)
    p = planner.assemble(t, r, ctx, list(ctx["menu"]))
    targets = [i for i in p["items"] if i["place"] == anchor]
    (item,) = targets
    ref = p["ideas"][item["id"]]
    assert (item["day"], item["time"], ref["code"], ref["slot"]) == (
        2,
        "15:00",
        code,
        "",
    )
    assert not ref["rank"]


@pytest.mark.parametrize(
    "order",
    [
        ["P01", "P03", "P04", "P05"],
        ["P03", "P04", "P01", "P02"],
        ["P04", "P02", "P03", "P01"],
    ],
)
def test_no_nested_stops(order):
    t, r, ctx = setup_case("厦门", "看看景色")
    p = planner.assemble(t, r, ctx, order)
    codes = {i["code"] for i in p["ideas"].values()}
    assert not ({"P03", "P04"} <= codes)
    assert not ("P01" in codes and codes & {"P02", "P03", "P04"})


def test_direct_match_is_not_model_rank():
    t, r, ctx = setup_case("北京", "带爸妈，别去长城，历史建筑和烤鸭都想试试")
    order = ["P04", "P05", "P06", "P07", "P08", "P10", "F03", "F05"]
    p = planner.assemble(t, r, ctx, order)
    assert p["discovery"]["ranked"] == order and p["discovery"]["catalog_matches"] == [
        "F02"
    ]
    meals = [v for v in p["ideas"].values() if v["code"].startswith("F")]
    assert len(meals) == 1 and meals[0]["code"] == "F02" and meals[0]["rank"] == 0


def test_food_restriction_does_not_empty_day():
    t, r, ctx = setup_case("北京", "想吃小吃但花生过敏，每天最多一站")
    p = planner.assemble(t, r, ctx, list(ctx["menu"]))
    assert [i["day"] for i in p["items"]] == [1, 2]
    assert not any(v["code"].startswith("F") for v in p["ideas"].values())


def test_evening_and_dish_are_separate():
    t, r, ctx = setup_case("上海", "想看夜景和吃生煎，不要东方明珠")
    p = planner.assemble(t, r, ctx, ["P02", "P01", "P03", "P07"])
    day = [i for i in p["items"] if i["day"] == 1]
    night = p["ideas"][day[-1]["id"]]
    assert night["slot"] == "晚上" and night["place"] == "外滩" and not day[-1]["time"]
    food = p["ideas"][day[0]["id"]]["food_tip"]
    assert food["id"] == "SH-F02" and all("生煎" not in i["place"] for i in p["items"])
    edit = deepcopy(p)
    edit["items"][0]["place"] = "改去别处"
    kept = db.keep_ideas(edit, p)
    assert day[0]["id"] not in kept and not any(i["slot"] for i in kept.values())


def test_child_panda_and_adult_limit():
    _, _, ctx = setup_case("成都", "带娃看熊猫")
    assert ctx["cap"] == 2 and "P01" in ctx["menu"]
    _, _, ctx = setup_case("成都", "带娃看熊猫，老人走不动")
    assert "P01" not in ctx["menu"]


def test_city_health_and_guard(client, monkeypatch):
    monkeypatch.setenv("TLS_PLANNER", "jiuwenswarm")
    health = client.get("/api/health").json()
    assert health["city_catalogs"]["北京"] == health["beijing_catalog"]
    assert sum(c["count"] for c in health["city_catalogs"].values()) == 77
    assert len({c["revision"] for c in health["city_catalogs"].values()}) == 6
    t = client.post(
        "/api/trips",
        headers=A,
        json=dict(
            name="两日",
            destination="杭州",
            person="小安",
            start="2027-03-20",
            end="2027-03-21",
        ),
    ).json()
    for change in (
        dict(strategy="beijing"),
        dict(mode="mock"),
        dict(catalog_revision=health["beijing_catalog"]["revision"]),
    ):
        action(
            client,
            t,
            "generate",
            code=409,
            **(dict(strategy="city", mode="real", text="散步") | change)
        )
    assert not read(client, t)["runs"]
