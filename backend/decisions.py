"""One approval per affected member and draft, independent of publication."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from fastapi import HTTPException


def questions(t):
    d = t["draft"]
    grouped = {}
    for issue in d["findings"]:
        if issue["category"] not in {"体力限制冲突", "最早出发冲突"}:
            continue
        for member_id in issue.get("member_ids", []):
            grouped.setdefault(member_id, set()).add(issue["category"])
    expiry = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
    return [
        dict(
            id=uuid4().hex,
            run_id=d["run_id"],
            draft_id=d["id"],
            version=t["version"],
            target_member_id=mid,
            prompt="、".join(sorted(issues))
            + "。请看过本版安排后决定是否接受，拒绝后需修改草稿。",
            status="waiting",
            expires_at=expiry,
        )
        for mid, issues in grouped.items()
    ]


def status(t, q):
    d = t["draft"]
    if (
        not d
        or d["stale"]
        or t["version"] != q["version"]
        or d["id"] != q["draft_id"]
        or d["run_id"] != q["run_id"]
    ):
        return "stale"
    if q["status"] == "waiting" and datetime.fromisoformat(
        q["expires_at"]
    ) <= datetime.now(timezone.utc):
        return "expired"
    return q["status"]


def answer(t, m, b):
    q = next(
        (x for x in t.get("interactions", []) if x["id"] == b.get("interaction_id")),
        None,
    )
    if (
        not q
        or any(q[k] != b.get(k) for k in ("draft_id", "run_id"))
        or status(t, q) != "waiting"
    ):
        raise HTTPException(409, "确认已结束或草稿发生变化，请刷新")
    if q["target_member_id"] != m["id"]:
        raise HTTPException(403, "仅被询问的成员可以回答")
    if b.get("decision") not in ("accept", "reject"):
        raise HTTPException(422, "请选择接受或拒绝")
    run = next((r for r in t.get("runs", []) if r["id"] == q["run_id"]), None)
    if run and run.get("planner") == "jiuwenswarm":
        # FastAPI calls this synchronous route on a worker thread. No network I/O.
        import asyncio

        try:
            from .platform_team import controls

            asyncio.run(controls(t, q["id"]))
        except Exception as exc:
            raise HTTPException(503, "平台未确认收件，本次回答未保存，请重试") from exc
        run.setdefault("trace", []).append(dict(step="team_answer", status="succeeded"))
    q.update(
        status="approved" if b["decision"] == "accept" else "rejected",
        answered_at=datetime.now(timezone.utc).isoformat(),
    )
