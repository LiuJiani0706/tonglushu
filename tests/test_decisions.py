"""Approval belongs to the affected member. Publishing is a separate action."""

from uuid import uuid4
import pytest
from backend import store
from test_api import A, B, C, create, join, action, generate, read
from test_workspace import pref


def setup(c):
    t = create(c)
    join(c, t, B)
    join(c, t, C)
    action(
        c, t, "preferences", B, preferences=pref(earliest_start="11:00", max_stops=1)
    )
    for i, place in enumerate(["甲馆", "乙园"]):
        action(
            c,
            t,
            "material",
            place=place,
            booked=i == 0,
            confirmed=True,
            date=t["start"],
            time=["10:00", "16:00"][i],
        )
    s = generate(c, t)
    q = s["interactions"][0]
    assert len(s["interactions"]) == 1 and q["target_member_id"] == read(c, t, B)["me"]
    assert (
        q["status"] == "waiting"
        and q["run_id"] == s["draft"]["run_id"]
        and q["draft_id"] == s["draft"]["id"]
    )
    return t, dict(
        interaction_id=q["id"],
        run_id=q["run_id"],
        draft_id=q["draft_id"],
        decision="accept",
    )


def test_required_answer_not_bypassed_by_bulk_accept(client):
    t, args = setup(client)
    action(client, t, "publish", code=409, draft_id=args["draft_id"], accept=True)
    action(client, t, "answer", A, 403, **args)
    action(client, t, "answer", C, 403, **args)
    action(client, t, "answer", B, 409, **dict(args, run_id=uuid4().hex))
    action(client, t, "answer", B, 409, **dict(args, draft_id=uuid4().hex))
    assert read(client, t)["version"] == 0


def test_decision_is_idempotent_and_does_not_publish(client):
    t, args = setup(client)
    key = uuid4().hex
    for _ in range(2):
        action(client, t, "answer", B, key=key, **args)
    action(client, t, "answer", B, 409, **dict(args, decision="reject"))
    s = read(client, t)
    assert s["version"] == 0 and s["interactions"][0]["status"] == "approved"
    action(client, t, "publish", draft_id=args["draft_id"], accept=True)
    assert read(client, t, C)["version"] == 1
    assert not read(client, t)["interactions"]


def test_rejection_forces_revision(client):
    t, args = setup(client)
    action(client, t, "answer", B, **dict(args, decision="reject"))
    assert read(client, t)["interactions"][0]["status"] == "rejected"
    action(client, t, "publish", code=409, draft_id=args["draft_id"], accept=True)
    action(client, t, "preferences", B, preferences=pref())
    assert not generate(client, t)["interactions"]


def test_expired_decision_cannot_be_approved(client):
    t, args = setup(client)
    with store.transaction() as con:
        doc = store.get(con, t["id"])
        doc["interactions"][0]["expires_at"] = "2000-01-01T00:00:00+00:00"
        store.save(con, doc)
    assert read(client, t)["interactions"][0]["status"] == "expired"
    action(client, t, "answer", B, 409, **args)
    action(client, t, "publish", code=409, draft_id=args["draft_id"], accept=True)


def test_edit_invalidates_answer_and_old_buttons(client):
    t, args = setup(client)
    action(client, t, "answer", B, **args)
    s = read(client, t)
    action(client, t, "edit", draft_id=args["draft_id"], plan=s["draft"])
    d = read(client, t)
    assert d["interactions"][0]["status"] == "waiting"
    action(client, t, "answer", B, 409, **args)
    action(client, t, "publish", code=409, draft_id=d["draft"]["id"], accept=True)
