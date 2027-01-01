"""Platform absent must never degrade to a rule-based result."""

import asyncio
import importlib.util
import pytest
from fastapi import HTTPException
from backend import decisions
from test_api import create, action, read

installed = importlib.util.find_spec("jiuwenswarm") is not None


def test_platform_no_silent_fallback(client, monkeypatch):
    t = create(client)
    action(client, t, "material", place="测试馆", time="15:00", confirmed=True)
    monkeypatch.setenv("TLS_PLANNER", "jiuwenswarm")
    action(client, t, "generate", mode="real")
    state = read(client, t)
    run = state["runs"][-1]
    assert run["planner"] == "jiuwenswarm" and run["status"] == "failed"
    assert not state["draft"] and not state["published"]


def pending():
    return dict(
        id="trip",
        version=0,
        draft=dict(id="d", run_id="r", stale=False),
        runs=[dict(id="r", planner="jiuwenswarm")],
        interactions=[
            dict(
                id=i,
                run_id="r",
                draft_id="d",
                target_member_id=i,
                version=0,
                status="waiting",
                expires_at="2100-01-01T00:00:00+00:00",
            )
            for i in ("a", "b")
        ],
    )


def test_unavailable_router_keeps_waiting(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "backend.platform_team", None)
    t = pending()
    with pytest.raises(HTTPException) as exc:
        decisions.answer(
            t,
            dict(id="a"),
            dict(interaction_id="a", run_id="r", draft_id="d", decision="accept"),
        )
    assert exc.value.status_code == 503 and t["interactions"][0]["status"] == "waiting"


@pytest.mark.skipif(not installed, reason="optional JiuwenSwarm runtime")
def test_real_controls():
    from backend.platform_team import controls

    t = pending()
    assert asyncio.run(controls(t)) == 2
    with pytest.raises(ValueError):
        asyncio.run(controls(t, "ghost"))
    for i in ("a", "b"):
        decisions.answer(
            t,
            dict(id=i),
            dict(interaction_id=i, run_id="r", draft_id="d", decision="accept"),
        )
        assert asyncio.run(controls(t)) == int(i == "a")
    assert [q["status"] for q in t["interactions"]] == ["approved", "approved"]


@pytest.mark.skipif(not installed, reason="optional JiuwenSwarm runtime")
def test_real_coordinator_failure_and_isolation():
    from backend.platform_team import dispatch

    async def failed():
        raise ValueError("stop")

    async def ok():
        return 11

    async def exercise():
        return await asyncio.gather(
            dispatch("a", failed), dispatch("b", ok), return_exceptions=True
        )

    failed_result, good_result = asyncio.run(exercise())
    assert isinstance(failed_result, ValueError) and good_result == 11
