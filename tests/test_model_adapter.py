"""Real SDK Model + Workflow against a local synthetic provider, no external API."""

import asyncio, json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from backend.workflow import infer, run_workflow
from backend.models import Plan


def test_sdk_model_http_contract(monkeypatch):
    calls = []
    plan = dict(items=[], findings=[], explanation="本地协议夹具响应", requirements=[])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(
                (
                    self.path,
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            body = json.dumps(
                dict(
                    id="local-test",
                    object="chat.completion",
                    created=0,
                    model="local-contract",
                    choices=[
                        dict(
                            index=0,
                            finish_reason="stop",
                            message=dict(role="assistant", content=json.dumps(plan)),
                        )
                    ],
                )
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("MODEL_API_KEY", "local-fixture-not-a-secret")
    monkeypatch.setenv("MODEL_NAME", "local-contract")
    monkeypatch.setenv("MODEL_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("MODEL_PROVIDER", "OpenAI")
    try:
        t = dict(
            id="local",
            destination="北京",
            start="",
            end="",
            version=0,
            members=[dict(id="a", name="甲", active=True, preferences=None)],
            materials=[],
            requests=[],
            published=None,
        )
        stages = []
        output = asyncio.run(
            run_workflow(
                t, dict(mode="real", request="整理一下", member_id="a"), stages.append
            )
        )
        assert output["explanation"] == plan["explanation"] and len(stages) == 3
        assert calls[0][0] == "/v1/chat/completions"
        request = calls[0][1]
        assert request["model"] == "local-contract"
        assert "整理一下" in request["messages"][1]["content"]
        assert "token" not in request["messages"][1]["content"]
    finally:
        server.shutdown()
        server.server_close()
