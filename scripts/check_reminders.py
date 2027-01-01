"""Real wall-clock scheduled delivery from public API only, disposable SQLite."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile, sys, os, time

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "tests")]


def run():
    from backend.app import app
    from fastapi.testclient import TestClient
    from test_api import A, B, create, join, action, generate, read

    bj = timezone(timedelta(hours=8))
    # Keep at least 10 seconds for setup. Do not edit the database or mock clocks.
    with TestClient(app) as c:
        start = datetime.now(bj)
        due = (start + timedelta(seconds=70)).replace(second=0, microsecond=0)
        appointment = due + timedelta(minutes=1)
        day = appointment.date().isoformat()
        t = create(c, day, day)
        join(c, t)
        action(
            c,
            t,
            "material",
            place="测试预约馆",
            confirmed=True,
            booked=True,
            date=day,
            time=appointment.strftime("%H:%M"),
        )
        d = generate(c, t)["draft"]
        action(c, t, "publish", draft_id=d["id"], accept=True)
        for _ in range(2):
            action(
                c,
                t,
                "remind",
                B,
                version=1,
                item_id=d["items"][0]["id"],
                lead_minutes=1,
            )
        [r] = read(c, t, B)["reminders"]
        assert (
            datetime.fromisoformat(r["trigger_at"]) == due
            and r["status"] == "scheduled"
        )
        print(
            "started",
            start.isoformat(),
            "synthetic booking",
            appointment.isoformat(),
            "due",
            due.isoformat(),
            flush=True,
        )
    with TestClient(app) as c:
        assert read(c, t, B)["reminders"] == [r]
        time.sleep(max(0, (due - datetime.now(bj)).total_seconds() + 1))
        [event] = read(c, t, B)["reminders"]
        fired = datetime.fromisoformat(event["fired_at"]).astimezone(bj)
        print(
            "actual",
            fired.isoformat(),
            "late_ms",
            round((fired - due).total_seconds() * 1000),
            flush=True,
        )
        assert (
            event["status"] == "fired"
            and due <= fired < appointment
            and event["item_id"] == d["items"][0]["id"]
        )
        assert not read(c, t, A)["reminders"]
    with TestClient(app) as c:
        assert read(c, t, B)["reminders"] == [event] and read(c, t)["version"] == 1
    print(
        "PASS API only; wall clock, two restarts, one private reminder, no external messages"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            TLS_DB=tmp + "/qa.sqlite",
            TLS_STORE="sqlite",
            TLS_API_ONLY="1",
            TLS_PLANNER="baseline",
            PYTHON_DOTENV_DISABLED="1",
            MODEL_API_KEY="",
            MODEL_BASE_URL="",
            MODEL_NAME="",
        )
        run()
