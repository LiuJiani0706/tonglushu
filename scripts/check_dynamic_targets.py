"""Direct HTTP regression for reported wrong-stop edits; never relies on the JS guard."""

from time import monotonic, sleep
from uuid import uuid4

from check_platform_http import A, B, action, read
from check_request_times import main
from check_trip_changes import seed, publish

CASES = (
    "把颐和园推迟半小时",
    "第三站推迟半小时",
    "取消第三站",
    "把颐和园取消",
    "把北海公园推迟半小时",
    "把景山公园推迟半小时",
)


def run_request(c, t, text, log, *, dynamic=True):
    before = read(c, t)
    base = before["draft"] or before["published"]
    anchor = next(i for i in base["items"] if i["place"] == "景山公园")
    data = dict(
        op="generate",
        mode="real",
        target_item_id=anchor["id"],
        text=text,
        key=uuid4().hex,
    )
    if dynamic:
        data.update(
            strategy="dynamic",
            version=before["version"],
            draft_id=(before["draft"] or {}).get("id"),
        )
    resp = c.post("/api/trips/" + t["id"] + "/action", headers=A, json=data)
    code = resp.status_code
    trace = []
    error = ""
    rid = None
    if code == 200:
        rid = resp.json()["run_id"]
        limit = monotonic() + 240
        while monotonic() < limit:
            current = read(c, t)
            r = current["runs"][-1]
            assert r["id"] == rid
            if r["status"] != "running":
                break
            sleep(0.2)
        assert r["status"] in ("failed", "succeeded")
        trace = r.get("trace", [])
        error = r.get("error", "")
        if r["status"] == "succeeded":
            assert r["mode"] == "real" and r["planner"] == "jiuwenswarm"
            assert {"planner", "inspect_schedule", "auditor", "jiuwenswarm"} <= {
                e["step"] for e in trace if e["status"] == "succeeded"
            }
            assert current["draft"]["run_id"] == rid
        else:
            assert error
    else:
        assert code == 409, (code, resp.text)
        error = resp.json()["detail"]
    s = read(c, t)
    assert s["version"] == before["version"] and s["published"] == before["published"]
    assert (
        s["history"] == before["history"]
        and read(c, t, B)["published"] == before["published"]
    )
    if code != 200:
        assert s == before
    if error:
        assert s["draft"] == before["draft"]

    def rows(p):
        return [[i["place"], i["time"]] for i in (p or {}).get("items", [])]

    log(
        "target",
        scope="dynamic" if dynamic else "single",
        text=text,
        source="draft" if before["draft"] else "published",
        selected=anchor["place"],
        code=code,
        error=error,
        run_id=rid,
        trace=trace,
        base=rows(base),
        draft=rows(s["draft"]),
        published=rows(s["published"]),
    )
    print(text, code, error or rows(s["draft"]), flush=True)
    return code, error, s["draft"]


def reproduce(c, log):
    for n, text in enumerate(CASES):
        t = seed(c, log)
        code, error, d = run_request(c, t, text, log)
        if n < 5:
            assert code == 409 and error and d is None
        else:
            assert code == 200 and not error
            assert [i["time"] for i in d["items"]] == [
                "09:00",
                "13:00",
                "13:59",
                "18:00",
            ]
            publish(c, t, d, log, "matched place")

    # Single-stop adjustments use the published plan, not a dynamic draft.
    t = seed(c, log)
    for text in CASES[:5]:
        _, error, d = run_request(c, t, text, log, dynamic=False)
        assert error and d is None
    _, error, d = run_request(c, t, CASES[-1], log, dynamic=False)
    assert not error and [i["time"] for i in d["items"]] == [
        "09:00",
        "13:00",
        "13:30",
        "18:00",
    ]
    publish(c, t, d, log, "single")

    t = seed(c, log)
    for text in [
        "取消第10站",
        "提前半小时去天坛",
        "把颐和园改到下午三点",
        "跳过最后一站",
        "第二站颐和园推迟半小时",
    ]:
        code, error, d = run_request(c, t, text, log)
        assert code == 409 and error and d is None
    _, error, d = run_request(c, t, "推迟半小时，晚餐别动", log)
    assert not error and [i["time"] for i in d["items"]] == [
        "09:00",
        "13:00",
        "13:59",
        "18:00",
    ]
    d["items"][2]["time"] = "11:30"
    action(c, t, "edit", draft_id=d["id"], plan=d)
    # The draft now has the park at position three, despite storage order.
    for text in ("取消第二站", "把北海公园取消", "第三站改到明天"):
        code, error, d = run_request(c, t, text, log)
        assert code == 409 and error and len(d["items"]) == 4
    _, error, d = run_request(c, t, "取消第三站", log)
    assert not error and [i["place"] for i in d["items"]] == [
        "故宫博物院",
        "北海公园",
        "晚餐",
    ]
    assert d["items"][1]["time"] == "11:30"
    publish(c, t, d, log, "renumbered draft")


if __name__ == "__main__":
    main(reproduce)
