"""Exercise the isolated package. Only --live uses the local model."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from jsonschema.exceptions import ValidationError
from window_rules import (
    verify_input,
    inspect_slot,
    choices,
    feasible,
    review_answer,
    validate,
)

BASE = Path(__file__).resolve().parents[1]
EXPECTED = {"travel": "2026-12-26T15:50+08:00", "meeting": "2026-12-26T10:30Z"}


def example(name):
    return json.loads(
        (BASE / "examples" / (name + ".json")).read_text(encoding="utf-8")
    )


def refused(fn, *args):
    try:
        fn(*args)
    except (ValueError, ValidationError):
        return
    raise AssertionError("unexpected acceptance")


def offline(name):
    data = example(name)
    before = deepcopy(data)
    verify_input(data)
    row = inspect_slot(data, data["arrival"])
    assert row["hard"] and not row["unknown"]
    best = choices(data)[0]
    assert best["at"] == EXPECTED[name] and feasible(best) and not best["soft"]
    if name == "travel":
        assert (
            row["window"]["safe_margin_minutes"] == -35
            and best["window"]["safe_margin_minutes"] == 0
        )
    else:
        assert row["hard"] == ["busy:speaker"] and row["soft"] == ["early:chair"]
    for reply, state in [
        ("accept", "approved"),
        ("reject", "rejected"),
        ("expired", "expired"),
        ("yes", "pending"),
    ]:
        result = review_answer(data, [row, best], reply)
        assert (
            result["status"] == state
            and result["published"] is False
            and len(result["changes"]) == 1
        )
        assert result["locked_items"] == before["locked_items"]
    refused(review_answer, data, [row], "accept")
    for invalid in (
        dict(tools=["shell"]),
        dict(duration_minutes=True),
        dict(duration_minutes=0),
        dict(participants=data["participants"] * 2),
        dict(candidates=[data["arrival"]]),
        dict(unknown_field=1),
    ):
        refused(verify_input, dict(data, **invalid))
    evidence = data["constraints"]["evidence"][0]
    for records, code in [
        ([], "no_evidence"),
        ([dict(evidence, valid=False)], "no_evidence"),
        (
            [evidence, dict(evidence, id="other", cutoff="2026-12-27T00:00Z")],
            "disagreement",
        ),
    ]:
        changed = dict(data, constraints=dict(data["constraints"], evidence=records))
        assert inspect_slot(changed, data["arrival"])["unknown"] == [code]
        assert choices(changed) is None

    def failed(**kwargs):
        raise OSError("synthetic outage")

    assert inspect_slot(data, best["at"], checker=failed)["unknown"] == ["tool_failure"]
    assert choices(dict(data, candidates=[])) == []
    assert data == before
    print(
        "PASS rules",
        name,
        "including bad input, source conflict, tool failure, missing evidence, no candidates and decisions",
    )


async def duplicate():
    from run_local import Session

    host = Session(example("travel"), "accept", 1)
    await host.send_turn(host.id, "synthetic replay test", {}, None)
    try:
        await host.send_turn(host.id, "duplicate", {}, None)
    except ValueError:
        print("PASS duplicate reply refused")
        return
    raise AssertionError("duplicate accepted")


def run_case(name, case, reply, wanted):
    data = example(name)
    if case == "locked":
        data["locked_items"].append(
            dict(
                id=data["item_id"],
                start=data["arrival"],
                end=(
                    "2026-12-26T16:30+08:00"
                    if name == "travel"
                    else "2026-12-26T10:00Z"
                ),
            )
        )
    if case == "unknown":
        data["constraints"]["evidence"] = []
    if case == "unchanged":
        data["arrival"] = EXPECTED[name]
        data["candidates"].remove(EXPECTED[name])
    if case == "reverse":
        data["candidates"].reverse()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "request.json"
        path.write_text(json.dumps(data))
        args = [sys.executable, "-B", str(BASE / "scripts" / "run_local.py"), str(path)]
        args += ["--test-reply", reply] if reply else ["--wait", "1"]
        # Keep a pipe open without sending a byte to exercise a real timeout.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            with subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd=tmp
            ) as process:
                try:
                    rc = process.wait(timeout=400)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise
            err.seek(0)
            trace = err.read().decode()
            print(trace, end="", flush=True)
            assert rc == 0
            out.seek(0)
            result = json.loads(out.read())
    validate("output", result)
    assert (
        result["published"] is False and result["locked_items"] == data["locked_items"]
    )
    assert result["status"] == wanted and result["decision"] == (
        reply or "unanswered" if wanted in ("approved", "rejected") else "unanswered"
    )
    if case == "unknown":
        assert '"step": "invoke"' not in trace
    else:
        assert '"step": "check_window"' in trace
    if case in ("locked", "unknown"):
        assert (
            not result["changes"]
            and not result["proposed"]
            and '"step": "review"' not in trace
        )
    elif case == "unchanged":
        assert (
            not result["changes"]
            and result["proposed"] == data["arrival"]
            and '"role": "replanner"' not in trace
        )
    else:
        assert '"role": "replanner"' in trace and result["proposed"] == EXPECTED[name]
        assert result["changes"] == [
            dict(item_id=data["item_id"], before=data["arrival"], after=EXPECTED[name])
        ]
        assert result["checks"][0]["hard"] and feasible(result["checks"][-1])
    print(json.dumps(dict(scenario=name, case=case, result=result)), flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    for name in EXPECTED:
        offline(name)
    asyncio.run(duplicate())
    if "--live" in sys.argv:
        for name in EXPECTED:
            for args in [
                ("repair", "accept", "approved"),
                ("reverse", "reject", "rejected"),
                ("timeout", None, "expired"),
                ("locked", "accept", "infeasible"),
                ("unchanged", "accept", "approved"),
                ("unknown", "accept", "unknown"),
            ]:
                run_case(name, *args)
        print("PASS 12 cases, 10 real model workflows, 2 missing-evidence stops")
