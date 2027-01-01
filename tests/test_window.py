"""Travel entry and meeting check-in use the same time-window arithmetic."""

from datetime import datetime
import pytest
from test_api import create, action, generate, read


def source(cutoff="16:00", **changes):
    return dict(
        dict(id="ref", valid=True, cutoff=f"2026-12-20T{cutoff}:00+08:00"), **changes
    )


@pytest.mark.parametrize(
    "clock,verdict,margin",
    [
        ("15:40", "ok", 10),
        ("15:50", "ok", 0),
        ("15:51", "conflict", -1),
        ("16:00", "conflict", -10),
        ("16:25", "conflict", -35),
    ],
)
def test_latest_safe_entry(clock, verdict, margin):
    from backend.entry_window import check_window

    data = check_window("2026-12-20T" + clock + ":00+08:00", [source()], 10)
    assert data["verdict"] == verdict and data["safe_margin_minutes"] == margin
    assert (
        data["margin_minutes"] == margin + 10
        and data["latest_safe_arrival"] == "2026-12-20T15:50+08:00"
    )


def test_meeting_in_another_timezone_and_midnight_crossing():
    from backend.entry_window import check_window

    data = check_window("2026-12-19T15:50:00Z", [source("00:05")], 15)
    assert (
        data["verdict"] == "ok"
        and data["safe_margin_minutes"] == 0
        and data["latest_safe_arrival"] == "2026-12-19T23:50+08:00"
    )
    locked = check_window(
        "2026-12-19T15:50:00Z", [source("00:05")], 15, booking_date="2026-12-20"
    )
    assert locked["verdict"] == "conflict" and locked["rule_code"] == "wrong_date"


@pytest.mark.parametrize(
    "arrival,sources,code",
    [
        ("", [source()], "missing_arrival"),
        ("2026-12-20T15:30+08:00", [], "no_evidence"),
        ("2026-12-20T15:30+08:00", [source(valid=False)], "no_evidence"),
        (
            "2026-12-20T15:30+08:00",
            [source(), source("15:00", id="alt")],
            "disagreement",
        ),
    ],
)
def test_reject_ambiguous_evidence(arrival, sources, code):
    from backend.entry_window import check_window

    d = check_window(arrival, sources, 10)
    assert (
        d["verdict"] == "unknown"
        and d["rule_code"] == code
        and d["latest_safe_arrival"] is None
    )


@pytest.mark.parametrize(
    "clock,buffer",
    [
        ("16:30", 1),
        ("2026-12-20T16:30", 10),
        ("2026-12-20T16:30Z", -2),
        ("2026-12-20T16:30Z", True),
        ("2026-12-20T16:30:45Z", 0),
    ],
)
def test_minute_precision_and_invalid_input(clock, buffer):
    from backend.entry_window import check_window

    with pytest.raises(ValueError):
        check_window(clock, [source()], buffer)


def test_buffer_is_applied_and_recomputed_on_save(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        place="测试馆",
        date=t["start"],
        confirmed=True,
        time="15:55",
        cutoff="16:00",
        buffer_minutes=10,
        source="测试公告",
    )
    d = generate(client, t)["draft"]
    problem = next(f for f in d["findings"] if f["category"] == "入场缓冲不足")
    assert "15:50" in problem["suggestion"]
    d["items"][0]["time"] = "15:50"
    action(client, t, "edit", draft_id=d["id"], plan=d)
    assert not any(
        f["category"] == "入场缓冲不足" for f in read(client, t)["draft"]["findings"]
    )


def test_negative_buffer_is_not_a_later_cutoff(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        place="测试馆",
        date=t["start"],
        confirmed=True,
        time="15:55",
        cutoff="16:00",
        buffer_minutes=-10,
        code=422,
    )
