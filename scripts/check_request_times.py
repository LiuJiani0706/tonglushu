"""Replay the second integration report through an isolated real JiuwenSwarm API."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from check_platform_http import A, B, C, action, create, join, pref, read, serve

PARK = "景山公园"
MUSEUM = "首都博物馆"
VERIFY = {"jiuwenswarm", "inspect_schedule", "auditor", "planner"}


def rows(plan):
    return [[i["day"], i["place"], i["time"]] for i in (plan or {}).get("items", [])]


def trip(c, group=False):
    t = create(c, "2027-03-20", "2027-03-21")
    if group:
        for member in (B, C):
            join(c, t, member)
        action(
            c,
            t,
            "material",
            B,
            place=MUSEUM,
            time="10:20",
            date=t["start"],
            confirmed=True,
            booked=True,
            source="合成预约",
            cutoff="16:30",
        )
    action(c, t, "preferences", preferences=pref(wish=PARK))
    return t


def generate(
    c, t, log, text, *, day=1, clock=None, error=None, selected=False, expected=None
):
    before = read(c, t)
    if selected is True:
        selected = PARK
    target = ""
    if selected:
        target = next(
            i["id"] for i in before["published"]["items"] if i["place"] == selected
        )
    assert bool(error) != bool(clock or expected)
    start = monotonic()
    rid = action(c, t, "generate", mode="real", text=text, target_item_id=target)[
        "run_id"
    ]
    while monotonic() - start < 260:
        after = read(c, t)
        run = after["runs"][-1]
        assert run["id"] == rid
        if run["status"] != "running":
            break
        sleep(0.15)
    else:
        raise TimeoutError(text)
    draft = after["draft"]
    trace = run.get("trace", [])
    log(
        "request",
        text=text,
        selected=selected or "",
        run=rid,
        mode=run["mode"],
        planner=run["planner"],
        status=run["status"],
        seconds=round(monotonic() - start, 2),
        error=run.get("error"),
        draft=rows(draft),
        explanation=(draft or {}).get("explanation"),
        published=rows(after["published"]),
        trace=trace,
    )
    assert run["planner"] == "jiuwenswarm" and run["mode"] == "real"
    assert (
        after["published"] == before["published"]
        and after["version"] == before["version"]
    )
    assert after["history"] == before["history"]
    succeeded = {x["step"] for x in trace if x["status"] == "succeeded"}
    if error:
        assert run["status"] == "failed" and error in run["error"], text
        assert any(
            x["step"] == "request_time" and x["status"] == "failed" for x in trace
        )
        assert not succeeded.intersection(VERIFY)
        assert draft == before["draft"]
        return
    assert run["status"] == "succeeded" and VERIFY <= succeeded, text
    assert any(x.get("tool") == "inspect_schedule" for x in trace)
    assert draft["run_id"] == rid and draft["mode"] == "real"
    if expected is None:
        expected = [[day, PARK, clock]]
        if len(before["members"]) == 3:
            expected.insert(0, [1, MUSEUM, "10:20"])
    assert rows(draft) == expected, rows(draft)
    assert "未核实" not in draft["explanation"]
    if selected:
        assert next(i for i in draft["items"] if i["place"] == selected)["id"] == target
        assert [i for i in draft["items"] if i["id"] != target] == [
            i for i in before["published"]["items"] if i["id"] != target
        ]
    return draft


def publish(c, t, log, draft):
    state = read(c, t)
    members = (A, B, C) if len(state["members"]) == 3 else (A,)
    if len(members) > 1:
        action(c, t, "publish", B, 403, draft_id=draft["id"], accept=True)
    action(c, t, "publish", draft_id=draft["id"], accept=True)
    for who in members:
        saved = read(c, t, who)
        assert saved["version"] == state["version"] + 1 == len(saved["history"])
        assert not saved["draft"] and saved["published"]["items"] == draft["items"]
        for day, place, clock in rows(draft):
            assert f"## 第 {day} 天" in saved["published"]["markdown"]
            assert f"- {clock or '时间待定'} {place}" in saved["published"]["markdown"]
    log(
        "published", version=saved["version"], observers=len(members), items=rows(draft)
    )


def replay(c, log):
    for text, day in (
        ("第二天下午，15:00去景山公园", 2),
        ("第二天，15:00去景山公园", 2),
        ("第二天，下午，３：００去景山公园", 2),
    ):
        t = trip(c)
        publish(c, t, log, generate(c, t, log, text, day=day, clock="15:00"))
    generate(c, trip(c), log, "明天，15:00去景山公园", error="第几天")
    generate(c, trip(c), log, "第二天，3 月 20 日 15:00去景山公园", error="日期不一致")
    t = trip(c)
    publish(
        c, t, log, generate(c, t, log, "第一天下午３：００去景山公园", clock="15:00")
    )
    for text, error in (
        ("改为16:00或17:00", "明确的目标时刻"),
        ("从14:00改为16:00", "原时间"),
        ("把北海公园改为17:00", "地点"),
        ("把景山改为17:00", "地点"),
        ("景山公园不变，改为17:00", "保留所选站点"),
    ):
        generate(c, t, log, text, selected=True, error=error)
    generate(c, t, log, "从15:00改为16:00", selected=True, clock="16:00")
    # A bad replacement request must also leave an existing good draft intact.
    generate(c, t, log, "把北海公园改为17:00", selected=True, error="地点")
    generate(c, t, log, "改为下午５：００", selected=True, clock="17:00")
    publish(c, t, log, generate(c, t, log, "改为17:00", selected=True, clock="17:00"))

    t = trip(c, group=True)
    initial = generate(
        c, t, log, "保留首都博物馆预约，第一天下午15:00去景山公园。", clock="15:00"
    )
    publish(c, t, log, initial)
    generate(c, t, log, "把首都博物馆改为17:00", selected=True, error="地点")
    draft = generate(
        c,
        t,
        log,
        "保留首都博物馆预约，把景山公园改为16:00，其他安排不变",
        selected=True,
        clock="16:00",
    )
    plan = deepcopy(draft)
    plan["items"][1]["time"] = "16:30"
    plan["explanation"] = "提议将景山公园调到 13:20，保留其余安排。"
    action(c, t, "edit", draft_id=draft["id"], plan=plan)
    edited = read(c, t)["draft"]
    assert "13:20" not in edited["markdown"] and "16:30 景山公园" in edited["markdown"]
    assert any("手动安排" in f["category"] for f in edited["findings"])
    action(c, t, "publish", code=409, draft_id=edited["id"], accept=False)
    assert rows(read(c, t)["published"]) == rows(initial)
    log("manual_review", unaccepted_http=409, prior_version=1, items=rows(edited))
    action(c, t, "edit", draft_id=edited["id"], plan=draft)
    restored = read(c, t)["draft"]
    assert not any("手动安排" in f["category"] for f in restored["findings"])
    assert rows(restored) == rows(draft)
    publish(c, t, log, restored)
    generate(c, t, log, "把北海公园改为17:00", selected=True, error="地点")
    for member in (A, B, C):
        state = read(c, t, member)
        assert state["version"] == 2 and rows(state["published"]) == rows(draft)
        assert not state["draft"]


def main(scenario=replay, *, preview=False):
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 11))
    args = parser.parse_args()
    with args.log.open("x", encoding="utf-8") as out:
        for n in range(1, args.rounds + 1):

            def log(event, **fields):
                row = dict(
                    at=datetime.now(timezone.utc).isoformat(),
                    round=n,
                    event=event,
                    **fields,
                )
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)

            with TemporaryDirectory() as tmp:
                log(
                    "start",
                    openjiuwen=version("openjiuwen"),
                    workswarm=version("workswarm"),
                    model="qwen3:4b-instruct-2507-q4_K_M",
                    data="synthetic",
                    actors="automated",
                )
                with serve(tmp, preview=preview) as c:
                    scenario(c, log)
                log("PASS")
                print("PASS isolated HTTP round", n, flush=True)


if __name__ == "__main__":
    main()
