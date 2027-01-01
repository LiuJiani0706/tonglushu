import sqlite3, json, os
from contextlib import contextmanager
from pathlib import Path

DB = os.getenv("TLS_DB", str(Path(__file__).resolve().parents[1] / "data/trips.sqlite"))


def connect():
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15)
    c.execute(
        "CREATE TABLE IF NOT EXISTS trips(id TEXT PRIMARY KEY, body TEXT NOT NULL)"
    )
    return c


@contextmanager
def transaction():
    if os.getenv("TLS_STORE") == "cloudbase":
        from .cloud_store import transaction as cloud_transaction

        with cloud_transaction() as c:
            yield c
        return
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def get(c, id):
    if hasattr(c, "get_trip"):
        return c.get_trip(id)
    r = c.execute("SELECT body FROM trips WHERE id=?", (id,)).fetchone()
    return json.loads(r[0]) if r else None


def save(c, t):
    if hasattr(c, "save_trip"):
        c.save_trip(t)
        return
    c.execute(
        "INSERT OR REPLACE INTO trips VALUES (?,?)",
        (t["id"], json.dumps(t, ensure_ascii=False)),
    )


def all_trips(c):
    if hasattr(c, "all_trips"):
        return c.all_trips()
    return [json.loads(r[0]) for r in c.execute("SELECT body FROM trips")]
