"""Local, opt-in integration. Isolated database, synthetic identities, real model."""

import json
import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from time import monotonic
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def check(stage, state):
    from backend.app import app
    from fastapi.testclient import TestClient
    from test_api import A, B, C, create, join, action, read
    from test_workspace import pref

    print(
        "process",
        os.getpid(),
        stage,
        "openjiuwen",
        version("openjiuwen"),
        "workswarm",
        version("workswarm"),
        "e2a",
        version("openjiuwen-e2a"),
        os.environ["MODEL_NAME"],
        flush=True,
    )
    with TestClient(app) as c:
        if stage == "create":
            t = create(c)
            for who in (B, C):
                join(c, t, who)
                action(
                    c, t, "preferences", who, preferences=pref(earliest_start="11:00")
                )
            for p, tm in [("测试馆", "10:30"), ("测试公园", "15:00")]:
                action(
                    c,
                    t,
                    "material",
                    place=p,
                    time=tm,
                    date=t["start"],
                    confirmed=True,
                    booked=p == "测试馆",
                    source="合成",
                )
            start = monotonic()
            rid = action(
                c, t, "generate", mode="real", text="保留两站及所有原时刻，仅核查。"
            )["run_id"]
            s = read(c, t)
            r = s["runs"][-1]
            print(
                json.dumps(
                    dict(
                        run=rid,
                        elapsed=round(monotonic() - start, 2),
                        status=r["status"],
                        trace=r.get("trace"),
                        error=r.get("error"),
                    ),
                    ensure_ascii=False,
                ),
                flush=True,
            )
            assert (
                r["id"] == rid
                and r["status"] == "succeeded"
                and r["planner"] == "jiuwenswarm"
            )
            assert {x["step"] for x in r["trace"] if x["status"] == "succeeded"} >= {
                "jiuwenswarm",
                "auditor",
                "planner",
                "inspect_schedule",
                "team_questions",
            }
            assert [i["time"] for i in s["draft"]["items"]] == ["10:30", "15:00"]
            assert s["draft"]["items"][0]["status"] == "已预订"
            assert len(s["interactions"]) == 2 and not s["published"]
            state.write_text(t["id"])
        else:
            t = dict(id=state.read_text())
        s = read(c, t)
        who = B if stage == "create" else C
        mine = read(c, t, who)["me"]
        q = next(i for i in s["interactions"] if i["target_member_id"] == mine)
        assert q["status"] == "waiting"
        args = dict(
            interaction_id=q["id"],
            draft_id=q["draft_id"],
            run_id=q["run_id"],
            decision="reject" if stage == "reject" else "accept",
        )
        publish = dict(draft_id=q["draft_id"], accept=True)
        action(c, t, "publish", A, 409, **publish)
        action(c, t, "answer", A, 403, **args)
        key = uuid4().hex
        for _ in range(2):
            action(c, t, "answer", who, key=key, **args)
        action(c, t, "answer", who, 409, **args)
        s = read(c, t)
        statuses = sorted(i["status"] for i in s["interactions"])
        routed = [x for x in s["runs"][-1]["trace"] if x["step"] == "team_answer"]
        print(
            "scripted member",
            stage,
            statuses,
            "routed",
            len(routed),
            "version",
            s["version"],
            flush=True,
        )
        assert len(routed) == (1 if stage == "create" else 2)
        assert s["version"] == 0 and not s["published"]
        if stage == "accept":
            assert statuses == ["approved", "approved"]
            action(c, t, "publish", B, 403, **publish)
            key = uuid4().hex
            for _ in range(2):
                action(c, t, "publish", A, key=key, **publish)
            s = read(c, t, C)
            assert s["version"] == len(s["history"]) == 1
        else:
            assert statuses == [
                "approved",
                "waiting" if stage == "create" else "rejected",
            ]
            action(c, t, "publish", A, 409, **publish)
        print("PASS", stage, flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(
                os.environ,
                JIUWENSWARM_DATA_DIR=tmp + "/platform",
                TLS_DB=tmp + "/test.sqlite",
                TLS_STORE="sqlite",
                TLS_API_ONLY="1",
                TLS_PLANNER="jiuwenswarm",
                PYTHON_DOTENV_DISABLED="1",
                MODEL_NAME="qwen3:4b-instruct-2507-q4_K_M",
                MODEL_PROVIDER="OpenAI",
                MODEL_BASE_URL="http://127.0.0.1:11434/v1",
                MODEL_API_KEY="local-only",
                NO_PROXY="127.0.0.1,localhost",
            )
            for stage in ("create", os.getenv("CHECK_DECISION", "accept")):
                assert stage in ("create", "accept", "reject")
                subprocess.run(
                    [sys.executable, "-B", __file__, stage, tmp + "/state"],
                    env=env,
                    check=True,
                )
    else:
        check(sys.argv[1], Path(sys.argv[2]))
