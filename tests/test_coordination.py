"""Member attribution and evidence-backed checks, independent of model availability."""

import pytest
from test_api import A, B, C, create, join, action, read, generate
from test_workspace import pref
from backend.domain import changes


def setup(c):
    t = create(c)
    join(c, t)
    join(c, t, C)
    return read(c, t)


def categories(t):
    assert t["draft"], t["runs"][-1]
    return {f["category"] for f in t["draft"]["findings"]}


def test_member_intents_kept_separate_on_edit_and_after_response(client):
    t = setup(client)
    action(
        client,
        t,
        "preferences",
        A,
        preferences=pref("观景台", limits="不走台阶", diet="清淡"),
    )
    for who in [B, C]:
        action(client, t, "request", who, text="早点休息")
    t = generate(client, t)
    d = t["draft"]
    records = d["requirements"]
    assert {q.get("request_id") for q in records if q.get("request_id")} == {
        q["id"] for q in t["requests"]
    }
    assert any(q.get("priority") == "hard" and q["text"] == "不走台阶" for q in records)
    assert any(q.get("priority") == "soft" and q["text"] == "清淡" for q in records)
    qid = t["requests"][0]["id"]
    action(client, t, "respond", id=qid, status="暂不安排", explanation="已预约")
    action(client, t, "edit", draft_id=d["id"], plan={**d, "requirements": []})
    s = read(client, t)
    entries = {r.get("request_id"): r for r in s["draft"]["requirements"]}
    assert entries[qid]["member_id"] == s["members"][1]["id"]
    assert entries[qid]["status"] == "暂不安排"
    assert entries[t["requests"][1]["id"]]["status"] == "待处理"


@pytest.mark.parametrize(
    "p,category",
    [
        (pref(earliest_start="11:00"), "最早出发冲突"),
        (pref(max_stops=1), "体力限制冲突"),
        (pref(avoid="爬山"), "兴趣冲突"),
        (pref(budget_scope="每人总额", budget="300"), "预算分歧"),
        (pref(diet="素食"), "饮食分歧"),
        (pref(limits="不能早起"), "成员偏好冲突"),
        (pref(pace="轻松"), "成员偏好冲突"),
        (pref(budget_scope="全队日均", budget="300"), "预算分歧"),
        (pref(earliest_start="10:30"), "最早出发冲突"),
        (pref(limits="晚一点出门"), "成员偏好冲突"),
    ],
)
def test_preference_conflicts_and_recompute_after_update(client, p, category):
    t = setup(client)
    action(
        client,
        t,
        "preferences",
        preferences=pref(
            interests="爬山", diet="烤肉", budget_scope="每人总额", budget="1200"
        ),
    )
    action(client, t, "preferences", B, preferences=p)
    for n, place in enumerate(["预约馆", "山顶"]):
        action(
            client,
            t,
            "material",
            place=place,
            date=t["start"],
            time=["09:00", "16:00"][n],
            confirmed=True,
            booked=n == 0,
        )
    s = generate(client, t)
    assert category in categories(s)
    f = next(i for i in s["draft"]["findings"] if i["category"] == category)
    assert f["suggestion"] and f["evidence"]
    action(client, t, "preferences", B, preferences=pref())
    assert read(client, t)["draft"]["stale"]
    assert category not in categories(generate(client, t))


def test_comparable_budget_and_time_boundaries(client):
    t = setup(client)
    action(
        client,
        t,
        "preferences",
        preferences=pref(
            budget_scope="每人总额", budget="900", earliest_start="09:00", max_stops=1
        ),
    )
    action(
        client,
        t,
        "preferences",
        B,
        preferences=pref(budget_scope="全队日均", budget="900"),
    )
    action(
        client, t, "material", place="馆", date=t["start"], time="09:00", confirmed=True
    )
    s = generate(client, t)
    assert not (categories(s) & {"预算分歧", "最早出发冲突", "体力限制冲突"})


@pytest.mark.parametrize(
    "changeset",
    [
        dict(max_stops=0),
        dict(max_stops=True),
        dict(earliest_start="25:10"),
        dict(interests=["美食"]),
    ],
)
def test_reject_invalid_preference_values(client, changeset):
    action(
        client, create(client), "preferences", preferences=pref(**changeset), code=422
    )


def test_note_change_not_reported_as_fake_time_change():
    old = dict(id="a", day=1, place="馆", time="12:00", note="北门", status="计划")
    diff = changes(dict(items=[old]), dict(items=[dict(old, note="南门")]))
    assert "备注" in diff[0] and "南门" in diff[0] and "12:00" not in diff[0]
