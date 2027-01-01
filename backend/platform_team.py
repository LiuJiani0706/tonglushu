"""Local JiuwenSwarm Team runtime. SQLite owns the durable, authenticated draft."""

from contextlib import aclosing
from time import monotonic

from jiuwenswarm.runtime.session import (
    RuntimeSessionCoordinator,
    SessionWorkKind,
    TeamExecutionDetails,
    TeamWaiterKind,
)
from .decisions import status


class Platform:
    """Run the platform in the app, keeping the application's own persistence."""

    def __init__(self, initializer):
        from jiuwenswarm.runtime.service import AgentRuntime

        self.sessions = RuntimeSessionCoordinator()
        self.service = AgentRuntime(
            session_coordinator=self.sessions, initializer=initializer
        )


async def dispatch(run_id, operation, platform=None):
    """Execute the actual two-agent plan inside a platform-owned Team stream."""
    runtime = platform.sessions if platform else RuntimeSessionCoordinator()
    await runtime.register_session(run_id, "web")

    async def team(context):
        if context.request_id != run_id or not context.execution_id:
            raise RuntimeError("missing Team execution")
        if platform:
            active = platform.service.get_session_execution(context.execution_id)
            if (
                not active
                or active.session_id != run_id
                or active.work_kind != SessionWorkKind.TEAM_REQUEST
            ):
                raise RuntimeError("platform does not own this execution")
        yield await operation()

    try:
        stream = runtime.run_team_stream(
            run_id,
            run_id,
            SessionWorkKind.TEAM_REQUEST,
            team,
            details=TeamExecutionDetails(),
            channel_id="web",
        )
        async with aclosing(stream):
            results = [value async for value in stream]
        if len(results) != 1:
            raise RuntimeError("unfinished Team execution")
        return results[0]
    finally:
        if platform:
            await runtime.close_session(run_id)
        else:
            await runtime.close()


async def plan(t, r, progress, platform):
    from .swarm import propose

    if platform is None:
        raise RuntimeError("JiuwenSwarm is not running")
    start = monotonic()
    progress("JiuwenSwarm 团队会话", step="jiuwenswarm", status="running")
    try:
        proposal = await dispatch(r["id"], lambda: propose(t, r, progress), platform)
    except BaseException:
        progress("JiuwenSwarm 会话中断", step="jiuwenswarm", status="failed")
        raise
    progress(
        "JiuwenSwarm 返回建议",
        step="jiuwenswarm",
        status="succeeded",
        elapsed_ms=round((monotonic() - start) * 1000),
    )
    return proposal


async def controls(t, reply=None, *, platform=None):
    """Restore only pending controls; settle exactly the authenticated caller's own ID.

    No prompts, members, decisions or business writes go into the platform. The
    caller commits the decision only if the runtime's remaining set agrees.
    """
    draft = t["draft"]
    session = draft["id"]
    run = draft["run_id"]

    def key(qid):
        return f"swarmflow:{run}:{session}:{qid}"

    pending = frozenset(
        key(q["id"]) for q in t.get("interactions", []) if status(t, q) == "waiting"
    )
    if not pending and reply is None:
        return 0
    runtime = platform.sessions if platform else RuntimeSessionCoordinator()
    await runtime.register_session(session, "web")

    async def ask(context):
        yield pending

    try:
        stream = runtime.run_team_stream(
            session,
            run,
            SessionWorkKind.TEAM_REQUEST,
            ask,
            details=TeamExecutionDetails(waiter_kind=TeamWaiterKind.PERSISTENT),
            interaction_ids=frozenset,
            channel_id="web",
        )
        async with aclosing(stream):
            async for event in stream:
                if event != pending:
                    raise ValueError("unexpected control set")
        if runtime.unanswered_interactions(session) != pending:
            raise ValueError("incomplete control registration")
        if platform and session not in platform.service.sessions_awaiting_answers():
            raise ValueError("platform did not register the questions")
        if reply is not None:
            target = key(reply)
            if target not in pending or not runtime.answered_interaction(
                session, target
            ):
                raise ValueError("reply not routed")
            pending = pending - {target}
            if runtime.unanswered_interactions(session) != pending:
                raise ValueError("another member's control changed")
        return len(pending)
    finally:
        if platform:
            await runtime.close_session(session)
        else:
            await runtime.close()
