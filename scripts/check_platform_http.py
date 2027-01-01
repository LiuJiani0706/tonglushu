"""Loopback-only end-to-end test with two concurrent synthetic respondents."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import sleep, monotonic
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_api import A, B, C, create, join, action, read
from test_workspace import pref


@contextmanager
def serve(tmp, *, web=False, review_path=None, preview=False):
    env = dict(
        PATH=os.environ["PATH"],
        HOME=tmp,
        JIUWENSWARM_DATA_DIR=tmp + "/instance",
        PYTHON_DOTENV_DISABLED="1",
        TLS_API_ONLY="0" if web else "1",
        TLS_PLANNER="jiuwenswarm",
        TLS_STORE="sqlite",
        TLS_DB=tmp + "/test.sqlite",
        MODEL_PROVIDER="OpenAI",
        MODEL_BASE_URL="http://127.0.0.1:11434/v1",
        MODEL_API_KEY="local-only",
        MODEL_NAME="qwen3:4b-instruct-2507-q4_K_M",
        NO_PROXY="127.0.0.1,localhost",
    )
    if preview:
        env["TLS_BEIJING_PREVIEW"] = "1"
    if review_path is not None:
        env["TLS_BEIJING_REVIEW"] = str(review_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        base = "http://127.0.0.1:" + str(listener.getsockname()[1])
        fd = listener.fileno()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "backend.app:app",
                "--fd",
                str(fd),
                "--no-access-log",
                "--log-level",
                "error",
            ],
            cwd=ROOT,
            env=env,
            pass_fds=(fd,),
        )
        try:
            with httpx.Client(base_url=base, trust_env=False, timeout=20) as c:
                deadline = monotonic() + 80
                while monotonic() < deadline and proc.poll() is None:
                    try:
                        health = (
                            c.get("/api/health", timeout=2).raise_for_status().json()
                        )
                        assert (
                            health["planner"] == "jiuwenswarm"
                            and health["real_configured"]
                        )
                        print("server", proc.pid, health["planner"], flush=True)
                        break
                    except httpx.TransportError:
                        sleep(0.25)
                else:
                    raise RuntimeError("local server did not start")
                yield c
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=10)
            assert proc.returncode in (0, -signal.SIGINT), proc.returncode


def test_run(tmp):
    with serve(tmp) as c:
        t = create(c)
        for who in (B, C):
            join(c, t, who)
            action(c, t, "preferences", who, preferences=pref(earliest_start="11:00"))
        for place, tm in (("测试馆", "10:30"), ("测试公园", "15:00")):
            action(
                c,
                t,
                "material",
                place=place,
                date=t["start"],
                time=tm,
                confirmed=True,
                booked=place == "测试馆",
                source="合成",
            )
        rid = action(
            c, t, "generate", mode="real", text="保留两站及所有原时刻，仅核查。"
        )["run_id"]
        start = monotonic()
        while monotonic() - start < 260:
            s = read(c, t)
            if s["runs"][-1]["status"] != "running":
                break
            sleep(0.2)
        run = s["runs"][-1]
        print(
            json.dumps(dict(run=rid, status=run["status"], trace=run.get("trace"))),
            flush=True,
        )
        assert run["id"] == rid and run["status"] == "succeeded"
        assert {e["step"] for e in run["trace"] if e["status"] == "succeeded"} >= {
            "jiuwenswarm",
            "inspect_schedule",
            "auditor",
            "planner",
            "team_questions",
        }
        assert len(s["interactions"]) == 2 and not s["published"]
        draft = s["draft"]["id"]
    with serve(tmp) as c:
        pending = read(c, t)
        assert pending["interactions"] == s["interactions"] and not pending["published"]
        barrier = Barrier(2)

        def respond(who):
            mid = read(c, t, who)["me"]
            q = next(x for x in pending["interactions"] if x["target_member_id"] == mid)
            args = dict(
                interaction_id=q["id"], draft_id=draft, run_id=rid, decision="accept"
            )
            barrier.wait(timeout=15)
            key = uuid4().hex
            action(c, t, "answer", who, key=key, **args)
            action(c, t, "answer", who, key=key, **args)
            action(c, t, "answer", who, 409, **args)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(respond, [B, C]))
        state = read(c, t)
        assert not state["published"] and state["version"] == 0
        assert [q["status"] for q in state["interactions"]] == ["approved", "approved"]
        assert sum(x["step"] == "team_answer" for x in state["runs"][-1]["trace"]) == 2
        key = uuid4().hex
        action(c, t, "publish", C, 403, draft_id=draft, accept=True)
        for _ in range(2):
            action(c, t, "publish", A, key=key, draft_id=draft, accept=True)
        for who in (A, B, C):
            state = read(c, t, who)
            assert len(state["history"]) == state["version"] == 1
            assert state["published"]["items"] == s["draft"]["items"]
        print(
            "PASS loopback HTTP, restart, two concurrent scripted replies, replay, organizer-only single publish",
            flush=True,
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with TemporaryDirectory() as tmp:
        test_run(tmp)
