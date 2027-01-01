"""Standalone SwarmFlow host. Loopback model only. No trip accounts or database."""

import argparse
import asyncio
from importlib.metadata import version
import json
import os
from pathlib import Path
import select
import sys
from time import monotonic
from uuid import uuid4

os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
from openjiuwen.core.common.logging.log_config import configure_log_config

configure_log_config(
    dict(
        backend="default",
        level="CRITICAL",
        output=[],
        interface_output=[],
        performance_output=[],
        propagate=False,
    )
)
from openjiuwen.agent_teams.workflow import AgentBackend, AgentResult, run_workflow
from openjiuwen.core.foundation.tool import tool
from openjiuwen.core.runner import Runner
from openjiuwen.core.single_agent import (
    AgentCard,
    ReActAgent,
    ReActAgentConfig,
    create_agent_session,
)
from window_rules import verify_input, inspect_slot, verdict, validate

MODEL = "qwen3:4b-instruct-2507-q4_K_M"


def event(name, **fields):
    print(
        json.dumps(dict(step=name, **fields), ensure_ascii=False),
        file=sys.stderr,
        flush=True,
    )


class Session(AgentBackend):
    def __init__(self, data, reply, wait):
        super().__init__()
        self.id = uuid4().hex
        self.data = data
        self.reply = reply
        self.wait = wait
        self.answered = False
        self.turns = 0

    async def run(self, prompt, opts, schema_json, *, call_key=None):
        self.turns += 1
        if self.turns > 3:
            raise ValueError("repair budget exhausted")
        audit = "verdict" in schema_json["properties"]
        role = "planner" if audit else "replanner"
        card = AgentCard(id=role + "_" + uuid4().hex, name=role, description=role)
        worker = ReActAgent(card)
        cfg = (
            ReActAgentConfig()
            .configure_model(MODEL)
            .configure_model_client(
                "OpenAI", "local-only", "http://127.0.0.1:11434/v1", MODEL, True
            )
            .configure_prompt_template(
                [
                    {
                        "role": "system",
                        "content": "You are a schedule "
                        + role
                        + ". Use the requested tool. Return only JSON with no markdown. Never give consent.",
                    }
                ]
            )
            .configure_max_iterations(4)
        )
        cfg.model_config_obj.temperature = 0
        cfg.model_config_obj.max_tokens = 128
        cfg.model_client_config.timeout = 120
        cfg.model_client_config.max_retries = 0
        worker.configure(cfg)
        calls = []

        @tool
        def check_window(slot: int) -> str:
            """Validate the original slot against locked intervals and evidence.

            Args:
                slot: Use integer 0 for the original arrival.
            """
            if slot != 0:
                raise ValueError("invalid slot")
            row = inspect_slot(self.data, self.data["arrival"])
            calls.append(slot)
            answer = dict(
                verdict=verdict(row),
                hard_count=len(row["hard"]),
                unknown_count=len(row["unknown"]),
            )
            event("check_window", **answer)
            return json.dumps(answer)

        if audit:
            worker.ability_manager.add_ability(check_window.card, check_window)
        start = monotonic()
        event("invoke", role=role, turn=self.turns)
        result = await worker.invoke(
            {"query": prompt},
            session=create_agent_session(session_id=uuid4().hex, card=card),
        )
        if result["result_type"] != "answer" or (audit and not calls):
            raise RuntimeError("agent incomplete or missing tool call")
        raw = result["output"].strip()
        if raw.startswith("```"):
            raw = raw.partition("\n")[2].rsplit("```", 1)[0].strip()
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("agent must return object")
        event(
            "answer",
            role=role,
            seconds=round(monotonic() - start, 2),
            tool_calls=len(calls),
            fields=len(obj),
            verdict=(
                obj.get("verdict")
                if obj.get("verdict") in ("conflict", "ok", "unknown")
                else None
            ),
            choice=obj.get("index") if type(obj.get("index")) is int else None,
        )
        return AgentResult(structured=obj, model=MODEL)

    async def ensure_member_name(self, *, kind, opts):
        if kind != "human":
            raise ValueError("unknown role")
        return "reviewer"

    async def open_session(self, *, kind, **kwargs):
        if kind != "human":
            raise ValueError("unknown role")
        return self.id

    async def send_turn(
        self, session_id, prompt, opts, schema_json, *, history=(), correlation_id=None
    ):
        if session_id != self.id or self.answered:
            raise ValueError("duplicate or invalid session")
        self.answered = True
        event("review", source="scripted" if self.reply else "terminal", prompt=prompt)
        reply = self.reply
        if reply is None:
            ready, _, _ = await asyncio.to_thread(
                select.select, [sys.stdin], [], [], self.wait
            )
            reply = sys.stdin.readline().strip() if ready else "expired"
        if reply not in ("accept", "reject", "expired"):
            reply = "unanswered"
        event("decision", decision=reply)
        return AgentResult(text=reply)

    async def close_session(self, session_id):
        if session_id != self.id:
            raise ValueError("wrong session")


async def main(cli):
    data = json.loads(cli.input.read_text(encoding="utf-8"))
    verify_input(data)
    host = Session(data, cli.test_reply, cli.wait)
    event("start", run=host.id, sdk=version("openjiuwen"), model=MODEL)
    await Runner.start()
    try:
        result = await asyncio.wait_for(
            run_workflow(
                str(Path(__file__).with_name("workflow.py")),
                backend=host,
                args=data,
                run_id=host.id,
            ),
            timeout=360 + cli.wait,
        )
        validate("output", result)
        event("finish", run=host.id, turns=host.turns, state=result["status"])
        print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        await Runner.stop()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("--wait", type=int, default=180)
    p.add_argument(
        "--test-reply",
        choices=("accept", "reject", "unanswered", "expired"),
        help="Synthetic QA only",
    )
    args = p.parse_args()
    if not 0 <= args.wait <= 600:
        p.error("wait must be 0..600 seconds")
    try:
        asyncio.run(main(args))
    except Exception as exc:
        event("failed", error=type(exc).__name__)
        raise SystemExit(1)
