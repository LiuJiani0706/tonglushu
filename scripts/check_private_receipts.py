"""Offline-only local QA. Never extract files, print fields, or save orders."""

from base64 import b64encode
from contextlib import chdir
from pathlib import Path
import os
import sys
import tempfile
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def images(archive):
    kinds = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}
    total = 0
    count = 0
    with ZipFile(archive) as z:
        for entry in z.infolist():
            path = Path(entry.filename)
            if entry.is_dir() or "__MACOSX" in path.parts or path.name.startswith("."):
                continue
            kind = kinds.get(path.suffix.lower())
            total += entry.file_size
            count += 1
            if (
                count > 100
                or total > 200_000_000
                or entry.file_size > 5_242_880
                or entry.flag_bits & 1
                or not kind
            ):
                raise ValueError(f"Unsupported member #{count}")
            yield kind, z.read(entry)
    if not count:
        raise ValueError("Empty archive")


def run(archive):
    from backend.app import app, store
    from fastapi.testclient import TestClient
    from backend.receipts import KINDS

    assert os.environ["TLS_OCR"] == "apple" and store.DB == os.environ["TLS_DB"]
    fields = [
        "ticket_type",
        "place",
        "date",
        "time",
        "cutoff",
        "date_hint",
        "time_window",
        "segments",
        "warnings",
    ]
    counts = dict.fromkeys(fields, 0)
    failures = []
    results = []
    with TestClient(app) as c:
        c.headers.update({"X-Identity": uuid4().hex})
        t = c.post(
            "/api/trips", json={"name": "测试", "person": "甲", "destination": "测试"}
        ).json()
        for n, (kind, raw) in enumerate(images(archive), 1):
            url = f"data:image/{kind};base64," + b64encode(raw).decode()
            r = c.post("/api/extract", json={"trip_id": t["id"], "image": url})
            if r.status_code != 200:
                print(n, r.status_code, flush=True)
                failures.append(n)
                continue
            d = r.json()
            results.append(d)
            assert d["source"] == "本机识别，待核对" and not d["note"]
            assert not {"confirmed", "booked", "shared", "image", "raw"} & d.keys()
            present = [k for k in fields if d[k]]
            if d.get("segments"):
                assert not d["place"] and not d["time"] and not d["date"]
                print(
                    "segments",
                    [
                        [k for k in ("place", "time", "date") if part.get(k)]
                        for part in d["segments"]
                    ],
                )
            for k in present:
                counts[k] += 1
            print(
                n,
                r.status_code,
                d["ticket_type"] if d["ticket_type"] in KINDS else "-",
                present,
                flush=True,
            )
        s = c.get("/api/trips/" + t["id"]).json()
        assert (
            not s["materials"]
            and not s["runs"]
            and not s["draft"]
            and s["version"] == 0
        )
        print(
            "files",
            n,
            "failed",
            len(failures),
            "candidates (coverage only)",
            counts,
            "stored",
            len(s["materials"]),
        )
        assert not failures
        return results


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass one local ZIP. Do not use -O.")
    file = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        os.environ.update(
            TLS_DB=str(Path(tmp) / "temp.sqlite"),
            TLS_STORE="sqlite",
            TLS_API_ONLY="1",
            TLS_OCR="apple",
            TLS_PLANNER="baseline",
            PYTHON_DOTENV_DISABLED="1",
            MODEL_API_KEY="",
            MODEL_BASE_URL="",
            MODEL_NAME="",
        )
        initial = run(file)
        for rep in range(2, int(os.getenv("TLS_OCR_REPEATS", "1")) + 1):
            result = run(file)
            if result != initial:
                raise RuntimeError("OCR result differed between repeated runs")
            print(
                "round",
                rep,
                "identical candidate fields across files",
                len(result),
                flush=True,
            )
