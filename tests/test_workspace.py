"""Travel state, first booking, access, and concurrent writes."""

import asyncio
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend.domain import review
from test_api import A, B, C, create, join, action, read, generate, material


def pref(wish="", **changes):
    return dict(
        dict(wish=wish, pace="适中", budget_scope="不确定", currency="CNY"), **changes
    )


def test_create_lost_response_key_is_scoped_to_creator(client):
    body = dict(key=uuid4().hex, person="小林", name="出发", destination="北京")

    def send(who, **kw):
        return client.post("/api/trips", headers=who, json={**body, **kw})

    first = send(A).json()
    assert send(A).json()["id"] == first["id"]
    assert send(B).json()["id"] != first["id"]
    assert send(A, destination="大理").status_code == 409
    assert len(client.get("/api/trips", headers=A).json()) == 1


@pytest.mark.parametrize("round_id", range(5))
def test_isolated_trips_same_nicknames_restart_and_rejoin(client, round_id):
    c = client
    trips = []
    for idx, city in enumerate(["北京", "大理"]):
        day = f"2026-12-{10+round_id+idx:02}"
        trip = c.post(
            "/api/trips",
            headers=A,
            json=dict(name="周末", person="同名", destination=city, start=day, end=day),
        ).json()
        group = (
            [A, B, C]
            if idx == 0
            else [A, {"X-Identity": "x" * 32}, {"X-Identity": "y" * 32}]
        )
        for h in group[1:]:
            c.post(
                "/api/join", headers=h, json=dict(invite=trip["invite"], person="同名")
            ).raise_for_status()
        for i, h in enumerate(group):
            action(c, trip, "preferences", h, preferences=pref(city + str(i)))
        action(
            c,
            trip,
            "material",
            place=city + "馆",
            confirmed=True,
            booked=True,
            date=day,
            time="10:00",
        )
        draft = generate(c, trip)["draft"]
        action(c, trip, "publish", draft_id=draft["id"], accept=True)
        trips.append((trip, group))
    with TestClient(app) as restart:
        for idx, (trip, group) in enumerate(trips):
            city = trip["destination"]
            other = trips[1 - idx][1][1]
            assert (
                restart.get("/api/trips/" + trip["id"], headers=other).status_code
                == 403
            )
            action(restart, trip, "request", other, 403, text="跨旅行")
            s = read(restart, trip)
            assert [m["preferences"]["wish"] for m in s["members"]] == [
                city + str(i) for i in range(3)
            ]
            assert (
                s["version"] == 1
                and s["published"] == s["history"][0]
                and s["draft"] is None
            )
            assert s["published"]["items"][0]["place"] == city + "馆"
            assert s["materials"][0]["date"] == trip["start"]
            assert not s["requests"] and "invite" not in read(restart, trip, group[1])
            before = s["revision"]
            join(restart, trip, group[1])
            assert read(restart, trip)["revision"] == before


def test_owner_only_and_empty_input_not_queued(client):
    t = create(client)
    join(client, t)
    action(client, t, "material", place="未确认", confirmed=False)
    action(client, t, "request", B, text="早点出发")
    action(client, t, "generate", code=422, mode="mock")
    action(client, t, "preferences", B, preferences=pref("想去的地方"))
    action(client, t, "generate", B, 403, mode="mock")
    assert not read(client, t)["runs"]
    assert generate(client, t)["draft"]["items"][0]["place"] == "想去的地方"


@pytest.mark.parametrize(
    "edit",
    [
        dict(day=2),
        dict(place="另一家分店"),
        dict(time="16:00"),
        dict(source_ids=[]),
        dict(status="候选"),
        dict(id="duplicate"),
    ],
)
def test_first_draft_cannot_forge_or_drop_booking(client, edit):
    t = create(client)
    material(client, t, booked=True)
    d = generate(client, t)["draft"]
    p = deepcopy(d)
    if "id" in edit:
        p["items"].append({**p["items"][0], **edit})
    else:
        p["items"][0].update(edit)
    action(client, t, "edit", draft_id=d["id"], plan=p, code=422)
    assert read(client, t)["draft"] == d


def test_source_revocation_invalidates_new_booking(client):
    t = create(client)
    ref = material(client, t, booked=True)
    d = generate(client, t)["draft"]
    action(client, t, "delete_material", id=ref["id"])
    action(client, t, "edit", draft_id=d["id"], plan=d, code=422)
    action(client, t, "publish", draft_id=d["id"], accept=True, code=409)


def test_member_join_invalidates_draft_and_permissions(client):
    t = create(client)
    material(client, t)
    d = generate(client, t)["draft"]
    join(client, t)
    assert read(client, t)["draft"]["stale"]
    assert read(client, t, B)["permissions"]["can_generate"] is False
    assert read(client, t)["permissions"]["can_generate"] is True
    action(client, t, "publish", draft_id=d["id"], accept=True, code=409)


@pytest.mark.parametrize(
    "prefs,conflict",
    [
        (pref("看晚霞"), False),
        (pref(diet="晚饭吃素"), False),
        (pref(limits="不吃晚饭"), False),
        (pref(limits="不能早起"), True),
        (pref(limits="晚一点出门"), True),
        (pref(pace="轻松"), True),
        (pref(limits="不要晚出门"), False),
    ],
)
def test_morning_conflict_only_for_explicit_preference(prefs, conflict):
    issues = review(
        [dict(id="m", place="馆", source_ids=[], time="09:00")],
        [],
        [dict(name="甲", preferences=prefs)],
    )
    assert any(i["category"] == "成员偏好冲突" for i in issues) == conflict


def test_parallel_packing_and_accounting_do_not_discard_plan(client, monkeypatch):
    from backend import workflow

    original = workflow.run_workflow
    t = create(client)
    material(client, t)

    async def concurrent(snapshot, run, progress):
        plan = await original(snapshot, run, progress)
        # Another session operates through the actual API during the run.
        await asyncio.to_thread(action, client, t, "task", title="充电器")
        await asyncio.to_thread(
            action,
            client,
            t,
            "expense",
            title="早餐",
            date=t["start"],
            payer=t["me"],
            participants=[t["me"]],
            cents=200,
        )
        return plan

    monkeypatch.setattr(workflow, "run_workflow", concurrent)
    s = generate(client, t)
    assert s["runs"][-1]["status"] == "succeeded" and s["draft"]
    assert s["expenses"][0]["cents"] == 200 and s["tasks"][0]["title"] == "充电器"


def test_other_member_cannot_trigger_workflow(client):
    t = create(client)
    join(client, t)
    material(client, t)
    action(client, t, "generate", B, 403, mode="mock")
    assert not read(client, t)["runs"]


def test_known_booking_outside_trip_does_not_move_to_first_day(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        place="馆",
        date="2026-11-30",
        time="10:00",
        confirmed=True,
        booked=True,
    )
    s = generate(client, t)
    assert not s["draft"] and s["runs"][0]["status"] == "failed"


def test_booking_without_travel_date_stays_unscheduled(client):
    t = create(client, "", "")
    material(client, t, booked=True)
    s = generate(client, t)
    assert (
        s["draft"]["items"][0]["status"] == "候选"
        and not s["draft"]["items"][0]["time"]
    )
    assert s["materials"][0]["booked"]


def test_requests_or_receipts_are_not_enough_without_confirmed_destination(client):
    t = create(client)
    action(client, t, "preferences", preferences=pref("   "))
    action(client, t, "generate", code=422)
    assert read(client, t)["runs"] == []
