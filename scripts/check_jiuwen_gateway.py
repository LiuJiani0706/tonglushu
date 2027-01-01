"""Loopback acceptance of the stock AgentServer, Gateway and local SwarmSkill."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from importlib.metadata import version
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx

HOST = "127.0.0.1"
MODEL = "qwen3:4b-instruct-2507-q4_K_M"


def ports():
    with socket.socket() as a, socket.socket() as b, socket.socket() as c:
        a.bind((HOST, 0))
        b.bind((HOST, 0))
        c.bind((HOST, 0))
        return a.getsockname()[1], b.getsockname()[1], c.getsockname()[1]


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


def local_model(root):
    import shutil

    modeldir = root / "models"
    catalog = Path.home() / ".ollama" / "models"
    relative = Path(
        "manifests/registry.ollama.ai/library/qwen3/4b-instruct-2507-q4_K_M"
    )
    manifest = json.loads((catalog / relative).read_bytes())
    (modeldir / relative).parent.mkdir(parents=True)
    shutil.copyfile(catalog / relative, modeldir / relative)
    (modeldir / "blobs").mkdir()
    for part in [manifest["config"], *manifest["layers"]]:
        digest = part["digest"].split(":")[1]
        if len(digest) != 64 or any(c not in "abcdef0123456789" for c in digest):
            raise ValueError("bad local model manifest")
        f = Path("blobs", "sha256-" + digest)
        (modeldir / f).symlink_to(catalog / f)
    port = ports()[0]
    env = dict(
        PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        HOME=str(root),
        OLLAMA_MODELS=str(modeldir),
        OLLAMA_HOST=f"{HOST}:{port}",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NOPRUNE="1",
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_CONTEXT_LENGTH="32768",
        OLLAMA_FLASH_ATTENTION="1",
        OLLAMA_KV_CACHE_TYPE="q8_0",
    )
    with (root / "model.log").open("wb") as log:
        proc = subprocess.Popen(
            [shutil.which("ollama"), "serve"],
            env=env,
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        base = f"http://{HOST}:{port}"
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError("Model exited")
            try:
                models = (
                    httpx.get(base + "/api/tags", timeout=2, trust_env=False)
                    .raise_for_status()
                    .json()
                )
                assert [m["name"] for m in models["models"]] == [MODEL]
                return proc, base
            except httpx.TransportError:
                time.sleep(0.5)
        raise TimeoutError("No local model")
    except BaseException:
        stop(proc)
        raise


def close_worker(root, env):
    """The stock Front detaches its resident worker. Close it before removing its profile."""
    code = """
import asyncio
import psutil
from jiuwenswarm.server.supervisor.shutdown import shutdown_resident_worker
from jiuwenswarm.server.supervisor.worker_process import default_socket_path
status=asyncio.run(shutdown_resident_worker(socket_path=default_socket_path(),timeout=45))
if not status.get("ok"):
    raise RuntimeError("Worker shutdown failed")
if not status.get("absent"):
    pid=status["pid"]
    assert not psutil.pid_exists(pid), "Worker still running"
    print("PASS resident worker stopped",pid,flush=True)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise RuntimeError(
            "Platform failed to confirm a clean resident worker shutdown"
        )
    receipt = next(
        (
            line
            for line in result.stdout.splitlines()
            if line.startswith("PASS resident worker stopped ")
        ),
        None,
    )
    if receipt:
        print(receipt, flush=True)
    return receipt


def check(root, archive, base, arrival):
    agent, web, tui = ports()
    bindir = Path(sys.executable).parent
    workspace = root / "instance"
    workspace.mkdir()
    env = dict(
        PATH=f"{bindir}:/usr/bin:/bin:/usr/sbin:/sbin",
        HOME=str(root),
        LANG="en_US.UTF-8",
        TMPDIR=str(root),
        PYTHONUNBUFFERED="1",
        JIUWENSWARM_DATA_DIR=str(workspace),
        AGENT_SERVER_HOST=HOST,
        AGENT_SERVER_PORT=str(agent),
        WEB_HOST=HOST,
        WEB_PORT=str(web),
        GATEWAY_PORT=str(tui),
        GATEWAY_HOST=HOST,
        OTEL_ENABLED="false",
        JIUWENSWARM_CONFIG_URL="off",
        ANONYMIZED_TELEMETRY="false",
        API_BASE=base + "/v1",
        MODEL_NAME=MODEL,
        API_KEY="local-only",
        ENDPOINT_PROFILE="ollama",
        MODEL_PROVIDER="OpenAI",
        NO_PROXY="localhost,127.0.0.1",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        HF_HUB_OFFLINE="1",
        UV_OFFLINE="1",
        PIP_NO_INDEX="1",
    )
    # Initialize the temporary profile once, following jiuwenswarm.app.
    prep = """
import os
from pathlib import Path
from jiuwenswarm.common.utils import prepare_runtime_workspace, ensure_gateway_config, get_env_file, prepare_local_gateway_config
prepare_runtime_workspace()
(Path(os.environ['JIUWENSWARM_DATA_DIR']) / 'agent/workspace/HEARTBEAT.md').touch()
file = get_env_file()
assert file.resolve().is_relative_to(Path(os.environ['JIUWENSWARM_DATA_DIR']))
file.write_text(''.join(f'{key}={os.environ[key]}\\n' for key in ('API_BASE','MODEL_NAME','API_KEY','MODEL_PROVIDER','ENDPOINT_PROFILE')))
cfg = file.with_name('config.yaml')
import yaml
settings=yaml.safe_load(cfg.read_text())
settings['models']['defaults'][0]['model_client_config']['supports_vision']=False
cfg.write_text(yaml.safe_dump(settings,allow_unicode=True,sort_keys=False))
assert ensure_gateway_config()
gateway = dict(os.environ)
prepare_local_gateway_config(gateway)
Path('gateway-dir').write_text(gateway['JIUWENSWARM_GATEWAY_CONFIG_DIR'])
"""
    with (root / "prepare.log").open("wb") as log:
        subprocess.run(
            [sys.executable, "-B", "-c", prep],
            cwd=root,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=60,
        )
    env["JIUWENSWARM_RUNTIME_WORKSPACE_READY"] = "1"
    children = []
    try:
        for name, args in [
            ("agentserver", ["--port", str(agent)]),
            (
                "gateway",
                [
                    "--agent-server-url",
                    f"ws://{HOST}:{agent}",
                    "--host",
                    HOST,
                    "--port",
                    str(web),
                ],
            ),
        ]:
            if name == "gateway":
                env["JIUWENSWARM_GATEWAY_CONFIG_DIR"] = (
                    root / "gateway-dir"
                ).read_text()
                # A warm-up handshake can leave Gateway reporting agent_ready=False.
                limit = time.monotonic() + 70
                while "runtime worker agent_ready pid=" not in (
                    root / "agentserver.log"
                ).read_text(errors="replace"):
                    if children[0].poll() is not None or time.monotonic() > limit:
                        raise RuntimeError("No worker readiness notification")
                    time.sleep(0.25)
            with (root / f"{name}.log").open("wb") as log:
                children.append(
                    subprocess.Popen(
                        [str(bindir / ("jiuwenswarm-" + name)), *args],
                        cwd=root,
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                        stdin=subprocess.DEVNULL,
                    )
                )
        print("processes", [p.pid for p in children], flush=True)
        from websockets.sync.client import connect

        start = time.monotonic()
        while True:
            if any(p.poll() is not None for p in children):
                raise RuntimeError("Platform process exited during startup")
            try:
                ws = connect(
                    f"ws://{HOST}:{web}/ws",
                    open_timeout=5,
                    proxy=None,
                    max_size=16000000,
                )
                break
            except OSError:
                if time.monotonic() - start > 60:
                    raise
                time.sleep(0.5)
        with ws:
            ack = json.loads(ws.recv(timeout=10))
            assert ack.get("type") == "event" and ack.get("event") == "connection.ack"
            print("PASS connection.ack", flush=True)

            def call(method, params=None):
                rid = uuid4().hex
                ws.send(
                    json.dumps(
                        dict(
                            type="req",
                            id=rid,
                            method=method,
                            params=params or {},
                            is_stream=method == "chat.send",
                        )
                    )
                )
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    data = json.loads(
                        ws.recv(timeout=max(0.1, deadline - time.monotonic()))
                    )
                    if data.get("type") == "res" and data.get("id") == rid:
                        if not data.get("ok"):
                            raise RuntimeError(f"{method} failed: {data.get('code')}")
                        print("response", method, rid, flush=True)
                        return data.get("payload") or {}, rid
                raise TimeoutError(method)

            status, _ = call("connection.status")
            assert (
                status["agent_ready"] is True
            ), "Gateway has not observed worker readiness"
            session, _ = call("session.create")
            sid = session["session_id"]
            assert sid
            before, _ = call("skills.list", dict(session_id=sid))
            assert not any(e.get("name") == "window-planner" for e in before["skills"])
            result, _ = call(
                "skills.import_local", dict(session_id=sid, path=str(archive))
            )
            assert result["success"] and result["skill"]["name"] == "window-planner"
            skills, _ = call("skills.list", dict(session_id=sid))
            matches = [e for e in skills["skills"] if e.get("name") == "window-planner"]
            assert (
                len(matches) == 1
                and matches[0]["kind"] == "swarm-skill"
                and matches[0]["source"] == "local"
            )
            print(
                "PASS worker ready, session created, window-planner listed as local swarm-skill",
                flush=True,
            )
            q = f"只做心算，不调用工具。行程原定{arrival}，提前10分钟后是几点？只回复24小时制的时刻。"
            accepted, request_id = call(
                "chat.send",
                dict(
                    session_id=sid,
                    mode="agent",
                    query=q,
                    content=q,
                    supports_user_interaction=False,
                ),
            )
            assert accepted["accepted"] and accepted["session_id"] == sid
            receive_answer(ws, sid, request_id, arrival)
            # Finish the platform's auxiliary requests before closing its worker.
            drain(root)
    finally:
        for p in reversed(children):
            stop(p)
        print("platform exit", [p.returncode for p in children], flush=True)
        receipt = close_worker(root, env)
    assert receipt and all(p.returncode == 0 for p in children)


def receive_answer(ws, sid, request_id, arrival):
    events = {}
    pieces = []
    deadline = time.monotonic() + 240
    required = (
        "chat.llm_call_start",
        "context.usage",
        "chat.llm_call_end",
        "chat.usage_metadata",
        "chat.final",
    )
    while time.monotonic() < deadline:
        data = json.loads(ws.recv(timeout=max(0.1, deadline - time.monotonic())))
        event = data.get("event")
        p = data.get("payload") or {}
        if event in ("error", "chat.error"):
            raise RuntimeError("Gateway returned an error")
        if p.get("session_id") != sid:
            continue
        if event == "chat.delta":
            pieces.append(p["content"])
        if event in required:
            events[event] = p
            print("event", event, flush=True)
        if event == "chat.final":
            break
    assert tuple(events) == required, tuple(events)
    last = events["chat.final"]
    assert all(p["execution_id"] == last["execution_id"] for p in events.values())
    assert all(
        p["runtime_event"]["worker_instance"]
        == last["runtime_event"]["worker_instance"]
        for p in events.values()
    )
    assert all(
        p["request_id"] == request_id
        for name, p in events.items()
        if name != "context.usage"
    )
    usage = events["chat.usage_metadata"]["metadata"]["usage_metadata"]
    assert usage["code"] == 0 and usage["model_name"] == MODEL
    assert usage["input_tokens"] > 0 and usage["output_tokens"] > 0
    expected = (datetime.strptime(arrival, "%H:%M") - timedelta(minutes=10)).strftime(
        "%H:%M"
    )
    assert last["content"].strip() == expected, "wrong answer"
    assert (
        "".join(pieces).strip() == expected
        and events["chat.llm_call_end"]["content"].strip() == expected
    )
    print(
        json.dumps(
            dict(
                execution=last["execution_id"],
                request=request_id,
                worker=last["runtime_event"]["worker_instance"],
                model=usage["model_name"],
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
                latency=usage["total_latency"],
                arrival=arrival,
                answer=last["content"].strip(),
            )
        ),
        flush=True,
    )


def drain(root):
    deadline = time.monotonic() + 150
    log = root / "model.log"
    while time.monotonic() < deadline:
        text = log.read_text(errors="replace")
        completed = [
            s for s in text.splitlines() if "[GIN]" in s and "/v1/chat/completions" in s
        ]
        if completed and time.time() - log.stat().st_mtime > 6:
            assert all("| 200 |" in s for s in completed), "non-200 local inference"
            print(
                "PASS local inference, HTTP 200 responses", len(completed), flush=True
            )
            return
        time.sleep(1)
    raise TimeoutError("Model still busy")


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--arrival", choices=["14:20", "15:40", "16:30"], default="14:20"
    )
    args = parser.parse_args()
    digest = hashlib.sha256(args.archive.read_bytes()).hexdigest()
    if digest != "d6ae3f4c060c5c1334d4b373ad3b3e27d811aab90cd91aea0f1061d5124c5171":
        raise ValueError("Expected the reviewed window-planner 0.1.0 ZIP")
    print(
        "workswarm",
        version("workswarm"),
        "gateway",
        version("openjiuwen-agent-gateway"),
        "archive",
        digest,
        flush=True,
    )
    with tempfile.TemporaryDirectory(prefix="tls-native-", dir="/private/tmp") as tmp:
        root = Path(tmp).resolve()
        archive = root / "window-planner.zip"
        archive.write_bytes(args.archive.read_bytes())
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == digest
        proc, base = local_model(root)
        try:
            check(root, archive, base, args.arrival)
        finally:
            stop(proc)
        assert proc.poll() is not None
        print("PASS official loopback gateway, real model answer, shutdown")


if __name__ == "__main__":
    main()
