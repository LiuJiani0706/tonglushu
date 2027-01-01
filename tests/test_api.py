from uuid import uuid4
import pytest
from backend import store
from backend.domain import uid

A = {"X-Identity": "a" * 32}
B = {"X-Identity": "b" * 32}
C = {"X-Identity": "c" * 32}


def create(c, start="2026-12-01", end="2026-12-03"):
    r = c.post(
        "/api/trips",
        headers=A,
        json=dict(
            name="北京慢游", destination="北京", person="小林", start=start, end=end
        ),
    )
    assert r.status_code == 200, r.text
    return r.json()


def action(c, t, op, who=A, code=200, **data):
    r = c.post(
        "/api/trips/" + t["id"] + "/action",
        headers=who,
        json={"op": op, "key": uuid4().hex, **data},
    )
    assert r.status_code == code, r.text
    return r.json()


def read(c, t, who=A):
    return c.get("/api/trips/" + t["id"], headers=who).json()


def join(c, t, who=B):
    return c.post(
        "/api/join", headers=who, json=dict(invite=t["invite"], person="同行人")
    ).json()


def material(c, t, **kw):
    return action(
        c,
        t,
        "material",
        place="故宫博物院",
        kind="官方信息",
        source="人工演示资料",
        date="2026-12-01",
        time="16:30",
        cutoff="16:00",
        confirmed=True,
        **kw
    )


def generate(c, t, mode="mock", text=""):
    action(c, t, "generate", mode=mode, text=text)
    t = read(c, t)
    return t


def test_identity_invite_privacy_and_exit(client):
    c = client
    t = create(c)
    assert c.get("/api/trips/" + t["id"], headers=B).status_code == 403
    join(c, t)
    join(c, t)
    assert len(read(c, t)["members"]) == 2
    action(c, t, "publish", B, 403)
    image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAC0lEQVR4nGNgQAYAAA4AAamRc7EAAAAASUVORK5CYII="
    material(c, t, image=image)
    assert "image" not in read(c, t, B)["materials"][0]
    assert all("token" not in m for m in read(c, t)["members"])
    action(c, t, "task", title="个人证件", personal=True)
    assert not read(c, t, B)["tasks"]
    action(c, t, "invite", active=False)
    assert (
        c.post(
            "/api/join", headers=C, json=dict(invite=t["invite"], person="丙")
        ).status_code
        == 404
    )
    assert c.get("/api/trips/" + t["id"], headers=B).status_code == 200
    action(c, t, "leave", B)
    assert c.get("/api/trips/" + t["id"], headers=B).status_code == 403


def test_generation_review_publish_change_restore(client):
    c = client
    t = create(c)
    join(c, t)
    material(c, t, booked=True, lat=39.9163, lng=116.3972)
    action(
        c,
        t,
        "preferences",
        B,
        preferences=dict(
            pace="轻松",
            budget_scope="不确定",
            currency="CNY",
            wish="什刹海",
            limits="晚出门",
        ),
    )
    t = generate(c, t)
    assert t["runs"][-1]["status"] == "succeeded"
    assert not t["published"] and t["version"] == 0
    d = t["draft"]
    assert any(f["category"] == "停止入场冲突" for f in d["findings"])
    assert any(f["category"] == "交通时间未知" for f in d["findings"])
    action(c, t, "publish", draft_id=d["id"], code=409)
    key = uid()
    action(c, t, "publish", draft_id=d["id"], accept=True, key=key)
    action(c, t, "publish", draft_id=d["id"], accept=True, key=key)
    t = read(c, t)
    assert t["version"] == 1 and len(t["history"]) == 1
    t = generate(c, t, text="下午少去一站")
    assert t["published"]["version"] == 1 and len(t["draft"]["items"]) == 1
    assert t["draft"]["items"][0]["status"] == "已预订"
    assert any("移除" in x for x in t["draft"]["changes"])
    p = t["draft"]
    action(c, t, "publish", draft_id=p["id"], accept=True)
    action(c, t, "restore", version=1)
    t = read(c, t)
    assert t["draft"]["base_version"] == 2 and t["version"] == 2
    assert all(f["status"] != "明确接受" for f in t["draft"]["findings"])
    action(c, t, "publish", draft_id=t["draft"]["id"], accept=True)
    assert read(c, t)["version"] == 3


def test_stale_draft_invalid_output_and_booking_protection(client):
    c = client
    t = create(c)
    material(c, t, booked=True)
    t = generate(c, t)
    action(c, t, "publish", draft_id=t["draft"]["id"], accept=True)
    t = generate(c, t)
    d = t["draft"]
    action(c, t, "edit", draft_id=d["id"], plan={**d, "items": []}, code=422)
    action(c, t, "request", text="明天晚出门")
    action(c, t, "publish", draft_id=d["id"], accept=True, code=409)
    action(c, t, "edit", draft_id=d["id"], plan=d)
    t = read(c, t)
    action(c, t, "publish", draft_id=d["id"], accept=True, code=409)
    action(c, t, "publish", draft_id=t["draft"]["id"], accept=True)
    assert read(c, t)["version"] == 2


def test_integer_aa_claims_and_idempotency(client):
    c = client
    t = create(c)
    join(c, t)
    join(c, t, C)
    t = read(c, t)
    ids = [m["id"] for m in t["members"]]
    key = uid()
    for _ in range(2):
        action(
            c,
            t,
            "expense",
            key=key,
            title="聚餐",
            cents=10000,
            payer=ids[0],
            participants=ids,
            date="2026-12-01",
        )
    t = read(c, t)
    assert len(t["expenses"]) == 1
    assert list(t["expenses"][0]["shares"].values()) == [3334, 3333, 3333]
    assert sum(x["net"] for x in t["balances"].values()) == 0
    action(
        c,
        t,
        "expense",
        title="代付",
        cents=100,
        payer=ids[0],
        participants=[ids[1]],
        date="2026-12-01",
    )
    action(
        c,
        t,
        "expense",
        title="错误",
        cents=-1,
        payer=ids[0],
        participants=ids,
        code=422,
    )
    action(
        c,
        t,
        "expense",
        title="错误",
        cents=100,
        payer=ids[0],
        participants=[],
        code=422,
    )
    action(c, t, "task", title="公共插排")
    task = read(c, t)["tasks"][0]
    action(c, t, "task", id=task["id"], state="claim")
    action(c, t, "task", B, 409, id=task["id"], state="claim")
    action(c, t, "task", id=task["id"], state="release")
    action(c, t, "task", B, id=task["id"], state="claim")
    action(c, t, "leave", B)
    assert read(c, t)["tasks"][0]["state"] == "未认领"
    expense = read(c, t)["expenses"][0]
    action(c, t, "void_expense", id=expense["id"])
    assert read(c, t)["expenses"][0]["void"]


def test_unknown_dates_duplicate_sources_and_failure(client):
    c = client
    t = create(c, "", "")
    s = action(c, t, "material", place="某餐厅 A 分店", kind="网友经验", confirmed=True)
    action(
        c,
        t,
        "material",
        place="某餐厅 A 分店",
        kind="网友经验",
        confirmed=True,
        code=409,
    )
    t = generate(c, t)
    assert t["draft"]["items"][0]["time"] == ""
    assert t["materials"][0]["date"] == ""
    d = t["draft"]
    t = generate(c, t, "real")
    assert t["runs"][-1]["status"] == "failed" and t["draft"]["id"] == d["id"]
    assert "MODEL_" in t["runs"][-1]["error"]
    action(c, t, "delete_material", id=s["id"])
    t = read(c, t)
    assert t["materials"][0]["deleted"] and not t["materials"][0]["confirmed"]


def test_restart_persists_and_interrupts_tasks(client):
    c = client
    t = create(c)
    with store.transaction() as conn:
        saved = store.get(conn, t["id"])
        saved["runs"].append(dict(id=uid(), status="running"))
        store.save(conn, saved)
    from fastapi.testclient import TestClient
    from backend.app import app

    with TestClient(app) as again:
        recovered = read(again, t)
        assert (
            recovered["name"] == t["name"]
            and recovered["runs"][-1]["status"] == "failed"
        )


@pytest.mark.parametrize(
    "data",
    [
        {"start": "bad", "end": "bad"},
        {"start": "2026-12-04", "end": "2026-12-01"},
        {"name": ""},
    ],
)
def test_validation(client, data):
    body = dict(name="旅行", destination="北京", person="甲")
    body.update(data)
    assert client.post("/api/trips", headers=A, json=body).status_code == 422


def test_demo_runs_sdk_and_marks_synthetic(client):
    r = client.post("/api/demo", headers=A)
    assert r.status_code == 200
    t = read(client, r.json())
    assert t["demo"] and t["runs"][-1]["status"] == "succeeded"
    assert len(t["members"]) == 3 and len(t["draft"]["items"]) >= 4
    assert all("演示" in s["source"] for s in t["materials"])


def test_restore_cannot_remove_new_booking(client):
    c = client
    t = create(c)
    material(c, t)
    t = generate(c, t)
    action(c, t, "publish", draft_id=t["draft"]["id"], accept=True)
    action(
        c,
        t,
        "material",
        place="酒店",
        date="2026-12-02",
        time="15:00",
        confirmed=True,
        booked=True,
    )
    t = generate(c, t)
    action(c, t, "publish", draft_id=t["draft"]["id"], accept=True)
    action(c, t, "restore", version=1, code=409)
    assert read(c, t)["version"] == 2


def test_concurrent_change_invalidates_inflight_run(client, monkeypatch):
    c = client
    t = create(c)
    material(c, t)  # Generation now requires a planning input.
    from backend import workflow

    original = workflow.run_workflow

    async def conflict(snapshot, run, progress):
        result = await original(snapshot, run, progress)
        with store.transaction() as conn:
            current = store.get(conn, t["id"])
            current["revision"] += 1
            store.save(conn, current)
        return result

    monkeypatch.setattr(workflow, "run_workflow", conflict)
    t = generate(c, t)
    assert t["runs"][-1]["status"] == "failed" and not t["draft"]
    assert "协作数据已变化" in t["runs"][-1]["error"]
