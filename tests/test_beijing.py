"""Pure logic and import checks only. Real agent coverage is in scripts/check_beijing.py."""

import csv
from copy import deepcopy
import pytest

from backend import beijing as bj
from backend import beijing_catalog as db
from backend.request_times import TimeRequestError
from test_api import A, B, create, action, join, read
from test_workspace import pref


@pytest.fixture(autouse=True)
def preview(monkeypatch):
    monkeypatch.setenv("TLS_BEIJING_PREVIEW", "1")
    monkeypatch.delenv("TLS_BEIJING_REVIEW", raising=False)


def trip(prefs=None):
    return dict(
        destination="北京",
        start="2027-03-19",
        end="2027-03-21",
        members=[dict(active=True, id="a", name="同行人", preferences=prefs)],
        materials=[],
        history=[],
        published=None,
        requests=[],
    )


def context(text, t=None):
    t = t or trip()
    r = dict(
        request=text, **bj.admission(t, {"allow_preview": True}, "jiuwenswarm", text)
    )
    ctx = bj.build_context(t, r, lambda *a, **kw: None)
    return t, r, ctx


def export(path, columns, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def sample(num="P01", name="故宫博物院", review="通过"):
    return {
        "编号": num,
        "名称": name,
        "片区": "中轴线",
        "审核": review,
        "出处": "https://example.org/sample",
        "意见": "意见不应进入模型",
    }


@pytest.mark.parametrize("state", ["待审核", "需修改", "不收录"])
@pytest.mark.parametrize("columns", [db.COLUMNS, db.MULTI])
def test_review_import(tmp_path, monkeypatch, state, columns):
    path = tmp_path / "review.csv"
    rows = [sample(), sample("P02", "景山公园", state), sample("R01", "组合路线")]
    if columns == db.MULTI:
        for i, row in enumerate(rows):
            row.update(
                编号="BJ-" + row["编号"],
                城市="北京",
                类别="组合路线" if i == 2 else "景点与街区",
                来源读取情况="摘要",
            )
        rows.append(dict(rows[0], 编号="SH-P01", 城市="上海"))
    export(path, columns, rows)
    monkeypatch.setenv("TLS_BEIJING_REVIEW", str(path))
    data = db.catalog()
    assert data["status"] == "通过" and [v["id"] for v in data["places"]] == ["P01"]
    assert data["places"][0]["summary_only"] == [True]
    assert "意见不应进入" not in repr(data)
    assert bj.admission(trip(), {}, "jiuwenswarm", "历史")["catalog_status"] == "通过"
    export(path, columns, [dict(rows[0], 审核="不收录")])
    assert db.info()["count"] == 0


@pytest.mark.parametrize(
    "reason",
    ["missing", "wrong", "duplicate", "no_source", "unsafe", "name", "bad_state"],
)
def test_bad_files_never_trigger_preview(tmp_path, monkeypatch, reason):
    p = tmp_path / "invalid.csv"
    monkeypatch.setenv("TLS_BEIJING_REVIEW", str(p))
    if reason == "wrong":
        p.write_text("a,b\n1,2\n")
    elif reason != "missing":
        rows = dict(
            duplicate=[sample(), sample()],
            no_source=[dict(sample(), 出处="")],
            unsafe=[dict(sample(), 出处="javascript:void(0)")],
            name=[sample(name="另一家店")],
            bad_state=[sample(review="yes")],
        )
        export(p, db.COLUMNS, rows[reason])
    assert db.info()["count"] == 0
    with pytest.raises(TimeRequestError):
        db.catalog()


@pytest.mark.parametrize(
    "text,blocked",
    [
        ("不去故宫，安排三天", {"P01"}),
        ("故宫我去过了，想拍拍照", {"P01"}),
        ("避开博物馆和八达岭", {"P01", "P04", "P08", "P12"}),
        ("不喜欢爬山，带娃出门", {"P02", "P11", "P12"}),
        ("老人走不动，想看建筑", {"P02", "P11", "P12"}),
        ("不吃肉，但想看看老街", {"F01", "F02", "F03", "F04", "F05"}),
        ("花生过敏，想赏花", {"F01", "F02", "F03", "F04", "F05"}),
        ("长城就别去了，想去公园", {"P12"}),
        ("故宫不去，周边转转", {"P01"}),
        ("别给我排故宫，想吃小吃", {"P01"}),
        ("不要故宫、景山、北海，想看建筑", {"P01", "P02", "P03"}),
        ("故宫和长城都不去，其他你选", {"P01", "P12"}),
        ("只想逛博物馆", {"P02", "P03", "F03"}),
        ("只逛公园", {"P01", "P04", "P12", "F02"}),
    ],
)
def test_negatives(text, blocked):
    _, _, ctx = context(text)
    assert blocked.isdisjoint(ctx["menu"]) and not ctx["items"]


@pytest.mark.parametrize(
    "text,day,time,period",
    [
        ("第三天下午3点去景山", 3, "15:00", ""),
        ("第二天去景山公园，下午三点。第一天上午去北海公园", 2, "15:00", ""),
        ("景山，第二天下午；北海，第一天上午", 2, "", "下午"),
        ("三月二十一号傍晚去景山公园", 3, "", "傍晚"),
        ("D2 下午三点半去景山，别安排故宫", 2, "15:30", ""),
    ],
)
def test_requested_time_survives_discovery(text, day, time, period):
    t, r, ctx = context(text)
    plan = bj.assemble(t, r, ctx, list(ctx["menu"]))
    item = next(i for i in plan["items"] if i["place"] == "景山公园")
    assert (item["day"], item["time"], ctx["windows"].get(item["id"], "")) == (
        day,
        time,
        period,
    )
    assert not plan["ideas"][item["id"]]["slot"]


@pytest.mark.parametrize(
    "text",
    [
        "四日游",
        "玩两天",
        "第一天想去长城，但是带老人",
        "第一天还是第二天去景山",
        "第二天三点去景山",
        "必须去不存在的景点",
        "明天下午去故宫",
        "第三天上午去虚构馆",
        "第一天下午三点左右去景山",
    ],
)
def test_clarify(text):
    with pytest.raises(TimeRequestError):
        context(text)


@pytest.mark.parametrize(
    "text,n",
    [
        ("每天最多两个景点", 2),
        ("每天一站", 1),
        ("一天只去一个地方", 1),
        ("带老年人，每天只去一处", 1),
        ("带娃，别太赶", 2),
        ("北京三日游，每日最多 ２ 站", 2),
    ],
)
def test_stop_limit(text, n):
    t, r, ctx = context(text)
    assert ctx["cap"] == n
    plan = bj.assemble(t, r, ctx, list(ctx["menu"]))
    for d in (1, 2, 3):
        places = [i for i in plan["items"] if i["day"] == d]
        assert 1 <= len(places) <= n
        assert len({plan["ideas"][i["id"]]["area"] for i in places}) == 1


def test_a_monday_does_not_create_a_museum_booking():
    t = trip()
    t["start"] = t["end"] = "2027-03-22"
    t, r, ctx = context("我想看历史", t)
    plan = bj.assemble(t, r, ctx, list(ctx["menu"]))
    assert all(v["code"] not in {"P01", "P04", "P08"} for v in plan["ideas"].values())
    assert all(i["status"] == "候选" and not i["source_ids"] for i in plan["items"])


def test_ranking_provenance_no_silent_fallback():
    t, r, ctx = context("历史和美食")
    with pytest.raises(TimeRequestError):
        bj.assemble(t, r, deepcopy(ctx), ["P01", "F99"])
    with pytest.raises(TimeRequestError):
        bj.assemble(t, r, deepcopy(ctx), [])
    a = bj.assemble(t, r, deepcopy(ctx), ["P05", "F01", "P01"])
    b = bj.assemble(t, r, deepcopy(ctx), ["P01", "P03", "P08"])
    assert {v["code"] for v in a["ideas"].values()} == {"P01", "P05", "F01"}
    assert "F01" not in {v["code"] for v in b["ideas"].values()}
    x = deepcopy(a)
    x["items"][0]["place"] = "另一个地方"
    assert x["items"][0]["id"] not in db.keep_ideas(x, a)
    assert all(not v["slot"] for v in db.keep_ideas(x, a).values())


def test_no_user_identifiers_or_order_notes_in_ranking_prompt():
    t = trip(pref(interests="摄影"))
    t["members"][0].update(name="私密昵称", token="私密令牌")
    t["materials"] = [
        dict(
            confirmed=True,
            place="展馆",
            image="图像不外传",
            date=t["start"],
            id="隐私编号",
            deleted=False,
            booked=True,
            time="10:20",
            note="订单备注",
            lat=None,
            lng=None,
        )
    ]
    t, r, ctx = context("推荐", t)
    prompt = bj.ranking_prompt(t, r, ctx)
    assert "摄影" in prompt
    assert not any(
        x in prompt
        for x in ["私密昵称", "私密令牌", "图像不外传", "订单备注", "隐私编号"]
    )


def test_guardrails(client, monkeypatch):
    monkeypatch.setenv("TLS_PLANNER", "jiuwenswarm")
    t = create(client)
    join(client, t)
    data = dict(mode="real", strategy="beijing", text="推荐", allow_preview=True)
    action(client, t, "generate", B, 403, **data)
    for changes in (
        dict(mode="mock"),
        dict(text=""),
        dict(allow_preview=False),
        dict(catalog_revision="bad"),
        dict(target_item_id="x"),
    ):
        action(client, t, "generate", A, 409, **(data | changes))
    assert not read(client, t)["runs"]
    with pytest.raises(TimeRequestError):
        bj.admission(dict(trip(), destination="成都"), data, "jiuwenswarm", "推荐")
    with pytest.raises(TimeRequestError):
        bj.admission(trip(), data, "baseline", "推荐")
