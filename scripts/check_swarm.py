"""Actual local Ollama + openJiuwen + FastAPI. No private inputs, no deployed data."""

import os, sys, json, tempfile
from time import monotonic
from pathlib import Path
from uuid import uuid4
from importlib.metadata import version

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))


def run():
    from backend.app import app
    from fastapi.testclient import TestClient
    from test_api import A, B, C, create, join, action, read, generate

    print(
        "openjiuwen",
        version("openjiuwen"),
        "Ollama",
        os.environ["MODEL_NAME"],
        "SQLite isolated; simulated organizer actions",
        flush=True,
    )
    with TestClient(app) as c:
        t = create(c)
        join(c, t, B)
        join(c, t, C)
        action(
            c,
            t,
            "preferences",
            B,
            preferences=dict(
                pace="适中",
                budget_scope="不确定",
                currency="CNY",
                earliest_start="09:00",
            ),
        )
        for i, (p, tm) in enumerate(
            [("测试馆", "10:30"), ("测试公园", "15:00"), ("测试晚餐", "18:00")]
        ):
            action(
                c,
                t,
                "material",
                place=p,
                time=tm,
                date=t["start"],
                confirmed=True,
                booked=i == 0,
                source="合成",
            )
        old = None
        cases = [
            ("请保留所有三站和原时刻，检查可行性。", "15:00"),
            ("测试公园延迟30分钟，其他行程不动。", "15:30"),
            ("下午取消测试公园，保留预约和晚餐。", ""),
        ]
        for n, (request, clock) in enumerate(cases, 1):
            scope = {}
            if old:
                action(c, t, "request", B, text=request)
                scope["target_item_id"] = old["items"][1]["id"]
            start = monotonic()
            rid = action(c, t, "generate", mode="real", text=request, **scope)["run_id"]
            s = read(c, t, C)
            r = s["runs"][-1]
            print(
                json.dumps(
                    dict(
                        round=n,
                        run=rid,
                        status=r["status"],
                        elapsed=round(monotonic() - start, 2),
                        trace=r.get("trace", []),
                        stages=r["stages"],
                        error=r.get("error"),
                    ),
                    ensure_ascii=False,
                ),
                flush=True,
            )
            assert (
                r["id"] == rid
                and r["planner"] == os.environ["TLS_PLANNER"]
                and r["status"] == "succeeded"
            )
            assert {x["step"] for x in r["trace"] if x["status"] == "succeeded"} >= {
                "auditor",
                "planner",
                "inspect_schedule",
            }
            if r["planner"] == "jiuwenswarm":
                assert any(
                    x["step"] == "jiuwenswarm" and x["status"] == "succeeded"
                    for x in r["trace"]
                )
            assert s["published"] == old and s["version"] == n - 1
            d = s["draft"]
            print(
                "synthetic diff",
                d["changes"],
                "explanation",
                d["explanation"][:160],
                flush=True,
            )
            assert d["run_id"] == rid and d["mode"] == "real"
            assert [(i["place"], i["time"]) for i in d["items"]] == [
                ("测试馆", "10:30")
            ] + ([("测试公园", clock)] if clock else []) + [("测试晚餐", "18:00")]
            if old:
                assert (
                    old["items"][0] == d["items"][0]
                    and old["items"][-1] == d["items"][-1]
                )
            action(c, t, "publish", B, 403, draft_id=d["id"], accept=True)
            action(c, t, "publish", A, 409, draft_id=d["id"], accept=False)
            key = uuid4().hex
            for _ in range(2):
                action(c, t, "publish", draft_id=d["id"], accept=True, key=key)
            other = read(c, t, C)
            old = other["published"]
            assert (
                old["items"] == d["items"]
                and other["version"] == len(other["history"]) == n
            )
        print(
            "PASS 3 real runs; organizer actions simulated by API; one publish per decision, all 3 participants isolated from private data"
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use Python without -O")
    sys.path.insert(0, str(root / "tests"))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            TLS_DB=tmp + "/qa.sqlite",
            TLS_STORE="sqlite",
            TLS_API_ONLY="1",
            TLS_PLANNER="jiuwenswarm" if "--platform" in sys.argv else "swarm",
            JIUWENSWARM_DATA_DIR=tmp + "/platform",
            PYTHON_DOTENV_DISABLED="1",
            MODEL_NAME="qwen3:4b-instruct-2507-q4_K_M",
            MODEL_BASE_URL="http://127.0.0.1:11434/v1",
            MODEL_PROVIDER="OpenAI",
            MODEL_API_KEY="local-only",
            NO_PROXY="127.0.0.1,localhost",
        )
        run()
