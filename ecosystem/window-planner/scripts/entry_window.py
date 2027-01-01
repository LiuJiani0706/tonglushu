"""Portable, read-only deadline check. Python 3.11+, standard library only."""

from datetime import datetime, date, timezone, timedelta
import re


def _instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::00)?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("Provide a minute-precision ISO timestamp with UTC offset")
    return datetime.fromisoformat(value)


def check_window(arrival, evidence, buffer_minutes, booking_date=None):
    """Emit evidence IDs and both margins. Do not select among conflicting sources."""
    if type(buffer_minutes) is not int or buffer_minutes < 0:
        raise ValueError("buffer_minutes must be a nonnegative integer")
    result = dict(
        verdict="unknown",
        rule_code="no_evidence",
        evidence_ids=[],
        margin_minutes=None,
        safe_margin_minutes=None,
        latest_safe_arrival=None,
    )
    if not arrival:
        return dict(result, rule_code="missing_arrival")
    actual = _instant(arrival)
    deadlines = []
    for record in evidence:
        if (
            record.get("valid") is not True
            or not record.get("id")
            or not record.get("cutoff")
        ):
            continue
        result["evidence_ids"].append(record["id"])
        deadlines.append(_instant(record["cutoff"]))
    if not deadlines:
        return result
    if len(set(deadlines)) != 1 or len({d.utcoffset() for d in deadlines}) != 1:
        return dict(result, rule_code="disagreement")
    deadline = deadlines[0]
    if booking_date and (
        actual.astimezone(deadline.tzinfo).date() != date.fromisoformat(booking_date)
        or deadline.date() != date.fromisoformat(booking_date)
    ):
        return dict(result, verdict="conflict", rule_code="wrong_date")
    margin = int(
        (
            deadline.astimezone(timezone.utc) - actual.astimezone(timezone.utc)
        ).total_seconds()
        // 60
    )
    remaining = margin - buffer_minutes
    safe = deadline - timedelta(minutes=buffer_minutes)
    return dict(
        result,
        verdict="ok" if remaining >= 0 else "conflict",
        rule_code=(
            "within_window" if remaining >= 0 else "late" if margin < 0 else "buffer"
        ),
        latest_safe_arrival=safe.isoformat(timespec="minutes"),
        margin_minutes=margin,
        safe_margin_minutes=remaining,
    )


if __name__ == "__main__":
    import json
    import sys

    try:
        print(json.dumps(check_window(**json.load(sys.stdin)), ensure_ascii=False))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        sys.exit("Invalid input: check the ISO timestamps, evidence and buffer.")
