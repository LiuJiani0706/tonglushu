"""Small, opt-in, live test of two official pages and one public route estimate."""

from pathlib import Path
import tempfile, sys, os, json

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "tests")]


def run():
    from backend.app import app
    from fastapi.testclient import TestClient
    from test_api import A, create, action, read, generate

    with TestClient(app) as c:
        t = create(c, "2026-12-20", "2026-12-21")
        ids = []
        for i, p in enumerate(["故宫博物院", "景山公园"]):
            s = action(
                c,
                t,
                "material",
                place=p,
                date=t["start"],
                time=["16:00", "16:31"][i],
                confirmed=True,
            )
            ids.append(s["id"])
        before = read(c, t)

        def lookup(**kw):
            response = c.post(
                "/api/reference", headers=A, json=dict(trip_id=t["id"], **kw)
            )
            response.raise_for_status()
            d = response.json()
            print(
                json.dumps(
                    {k: v for k, v in d.items() if k not in ["id", "from_source_id"]},
                    ensure_ascii=False,
                ),
                flush=True,
            )
            return d

        guide = lookup(kind="venue", id=ids[0])
        route = lookup(kind="walk", id=ids[1], from_source_id=ids[0])
        assert read(c, t) == before
        assert guide["status"] == route["status"] == "advisory"
        assert (
            guide["opens"] < guide["cutoff"] < guide["closes"]
            and guide["reservation_required"]
        )
        assert route["transit_minutes"] > 1
        # Simulated manual adoption on isolated materials. The lookup never writes.
        for i, s in enumerate(before["materials"]):
            attrs = dict(
                id=s["id"],
                place=s["place"],
                date=s["date"],
                time=s["time"],
                confirmed=True,
            )
            if not i:
                attrs.update(
                    cutoff=guide["cutoff"], source=guide["source"], duration_minutes=30
                )
            else:
                attrs.update(
                    transit_minutes=route["transit_minutes"],
                    source=route["source"],
                    from_source_id=ids[0],
                )
            action(c, t, "material", **attrs)
        state = generate(c, t)
        issues = {f["category"] for f in state["draft"]["findings"]}
        print("rule review", sorted(issues), flush=True)
        assert "交通时间不足" in issues
        if guide["cutoff"] < "16:00":
            assert "停止入场冲突" in issues
        assert state["version"] == 0 and state["published"] is None
        print("PASS public lookup, simulated adoption, rule review, no publication")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            TLS_DB=tmp + "/qa.sqlite",
            TLS_STORE="sqlite",
            TLS_PUBLIC_LOOKUP="1",
            TLS_API_ONLY="1",
            TLS_PLANNER="baseline",
            PYTHON_DOTENV_DISABLED="1",
            MODEL_API_KEY="",
            MODEL_BASE_URL="",
            MODEL_NAME="",
        )
        run()
