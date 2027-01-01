"""Read-only validation of a single flexible slot against immutable intervals."""

import json
from datetime import date, timedelta
from pathlib import Path
from jsonschema import Draft202012Validator
from entry_window import _instant, check_window


def validate(name, data):
    path = Path(__file__).resolve().parents[1] / "schemas" / (name + ".json")
    Draft202012Validator(json.loads(path.read_text(encoding="utf-8"))).validate(data)


def verify_input(data):
    validate("input", data)
    date.fromisoformat(data["constraints"]["booking_date"])
    for rows in (
        data["participants"],
        data["locked_items"],
        data["constraints"]["evidence"],
    ):
        if len({item["id"] for item in rows}) != len(rows):
            raise ValueError("ambiguous id")
    if (
        type(data["duration_minutes"]) is not int
        or type(data["constraints"]["buffer_minutes"]) is not int
    ):
        raise ValueError("integer minutes required")
    slots = [data["arrival"]] + data["candidates"]
    if len({_instant(t) for t in slots}) != len(slots):
        raise ValueError("same instant repeated")
    for p in data["participants"]:
        if "prefer_after" in p:
            _instant(p["prefer_after"])
    for record in data["constraints"]["evidence"]:
        if record["cutoff"]:
            _instant(record["cutoff"])
    for row in data["locked_items"] + [
        i for p in data["participants"] for i in p["unavailable"]
    ]:
        if _instant(row["start"]) >= _instant(row["end"]):
            raise ValueError("empty interval")
        if row.get("id") == data["item_id"] and (
            _instant(row["start"]) != _instant(data["arrival"])
            or _instant(row["end"]) - _instant(row["start"])
            != timedelta(minutes=data["duration_minutes"])
        ):
            raise ValueError("target does not match its lock")


def inspect_slot(data, arrival, checker=check_window):
    start = _instant(arrival)
    end = start + timedelta(minutes=data["duration_minutes"])

    def overlap(block):
        return start < _instant(block["end"]) and _instant(block["start"]) < end

    hard, soft, unknown = [], [], []
    for lock in data["locked_items"]:
        if lock["id"] == data["item_id"]:
            if start != _instant(lock["start"]):
                hard.append("immutable")
        elif overlap(lock):
            hard.append("locked:" + lock["id"])
    for member in data["participants"]:
        if any(overlap(period) for period in member["unavailable"]):
            hard.append("busy:" + member["id"])
        if member.get("prefer_after") and start < _instant(member["prefer_after"]):
            soft.append("early:" + member["id"])
    try:
        report = checker(arrival=arrival, **data["constraints"])
        if report["verdict"] == "unknown":
            unknown.append(report["rule_code"])
        elif report["verdict"] == "conflict":
            hard.append(report["rule_code"])
        elif report["verdict"] != "ok":
            raise ValueError("tool response")
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, OverflowError):
        report = None
        unknown.append("tool_failure")
    return dict(at=arrival, hard=hard, soft=soft, unknown=unknown, window=report)


def feasible(row):
    return not row["hard"] and not row["unknown"]


def alternatives(data):
    return sorted(data["candidates"], key=_instant, reverse=data["goal"] == "latest")


def outcome(data, audits, state, decision="unanswered"):
    row = audits[-1]
    valid = feasible(row) and state in {"approved", "rejected", "pending", "expired"}
    change = valid and row["at"] != data["arrival"]
    result = dict(
        item_id=data["item_id"],
        status=state,
        decision=decision,
        proposed=row["at"] if valid else None,
        published=False,
        checks=audits,
        changes=(
            [dict(item_id=data["item_id"], before=data["arrival"], after=row["at"])]
            if change
            else []
        ),
        locked_items=data["locked_items"],
        questions=(
            []
            if state in ("approved", "rejected")
            else [
                {
                    "infeasible": "No safe candidate. Supply another window or review the lock.",
                    "unknown": "Verify the evidence or tool availability.",
                    "pending": "Confirm this proposal.",
                    "expired": "Start a new review.",
                    "invalid_choice": "Check the proposed candidate index.",
                }[state]
            ]
        ),
    )
    validate("output", result)
    return result


def verdict(row):
    return "unknown" if row["unknown"] else "conflict" if row["hard"] else "ok"


def choices(data):
    rows = [inspect_slot(data, t) for t in alternatives(data)]
    if any(r["unknown"] for r in rows):
        return None
    safe = [r for r in rows if feasible(r)]
    return sorted(safe, key=lambda row: len(row["soft"]))


def review_answer(data, audits, answer):
    if not feasible(audits[-1]):
        raise ValueError("cannot approve unresolved constraints")
    if answer in ("accept", "reject"):
        return outcome(
            data, audits, "approved" if answer == "accept" else "rejected", answer
        )
    return outcome(data, audits, "expired" if answer == "expired" else "pending")
