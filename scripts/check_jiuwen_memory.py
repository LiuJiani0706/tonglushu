"""Local JiuwenMemory SDK persistence and separation check using synthetic data only."""

from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

from jiuwen_memory.api import (
    Credentials,
    Scope,
    PermissionDeniedError,
    NotFoundError,
    assemble_runtime,
)
from jiuwen_memory.storage.kv_impl.sqlite_kv_store import SQLiteKVStore


def run(folder, stage, run_id):
    # The SDK's local dev authenticator issues two independent ordinary users.
    identities = {
        user: {"actor": {"org": "local", "user": user}} for user in ("alice", "bob")
    }
    authenticator = {"target": "dev", "params": {"identities": identities}}
    settings = {
        "security": {
            "default": {
                "target": "standard",
                "params": {"authenticator": authenticator},
            }
        }
    }
    store = SQLiteKVStore(str(folder / "check.sqlite"))
    runtime = assemble_runtime(config=settings, kv=store)
    try:
        owner = runtime.authenticate(Credentials(api_key="alice"))
        other = runtime.authenticate(Credentials(api_key="bob"))
        target = Scope(org="local", user="alice")
        content = "合成行程，下午集合，偏好步行。" + run_id
        index = folder / "unit-id"
        if stage == "write":
            units = runtime.api.add(content, target, security=owner)
            assert len(units) == 1 and units[0].content == content
            index.write_text(units[0].id)
        ref = index.read_text()
        assert runtime.api.get(ref, target, security=owner).content == content
        try:
            runtime.api.get(ref, target, security=other)
        except (PermissionDeniedError, NotFoundError) as exc:
            denied = type(exc).__name__
        else:
            raise AssertionError("A different user could read a private memory")
        print(
            json.dumps(
                dict(
                    stage=stage,
                    pid=os.getpid(),
                    run=run_id,
                    sdk=version("jiuwenmemory"),
                    matched=True,
                    other_user=denied,
                )
            ),
            flush=True,
        )
    finally:
        runtime.close()
        store.close()


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    if len(sys.argv) == 4 and sys.argv[1] in ("write", "read"):
        run(Path(sys.argv[2]), sys.argv[1], sys.argv[3])
        return
    run_id = uuid4().hex
    with tempfile.TemporaryDirectory() as folder:
        for stage in ("write", "read"):
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).resolve()),
                    stage,
                    folder,
                    run_id,
                ],
                check=True,
                timeout=60,
                cwd=folder,
                env={"HOME": folder, "PATH": os.defpath, "PYTHON_DOTENV_DISABLED": "1"},
            )
    print("PASS JiuwenMemory owner read after restart, cross-user access denied")


if __name__ == "__main__":
    main()
