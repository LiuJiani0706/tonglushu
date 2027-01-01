"""Synthetic cross-asset replay. Never reads the app database or submits a reply."""

import asyncio
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DAY = "2027-03-20"


def at(clock):
    return f"{DAY}T{clock}+08:00"


def tools_from_release():
    tools = {}
    for manifest in sorted((ROOT / "plugins").glob("*/manifest.json")):
        for record in json.loads(manifest.read_text(encoding="utf-8"))["tools"]:
            spec = importlib.util.spec_from_file_location(
                record["class"], manifest.parent / record["file"]
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            tool = getattr(module, record["class"])()
            assert tool.card.id not in tools
            tools[tool.card.id] = tool
    assert len(tools) == 7
    return tools


async def main():
    tools = tools_from_release()

    async def call(name, **data):
        value = await tools[name].invoke(data)
        assert value["success"], (name, value)
        return value["result"]

    original = [
        dict(
            id="tea", date=DAY, place="午茶", time="14:00", state="planned", sources=[]
        ),
        dict(
            id="gallery",
            date=DAY,
            place="展馆",
            time="15:50",
            state="booked",
            sources=["ticket"],
        ),
    ]
    edit = await call(
        "tls_parse_timeline",
        start=DAY,
        end=DAY,
        text="把午茶往后推半小时",
        selected="tea",
        items=[
            dict(
                id=r["id"],
                place=r["place"],
                day=1,
                time=r["time"],
                locked=r["state"] == "booked",
            )
            for r in original
        ],
    )
    assert (edit["status"], edit["action"], edit["time"]) == (
        "proposal",
        "set_time",
        "14:30",
    )
    revised = [dict(original[0], time=edit["time"]), original[1]]
    print("P02  午茶从 14:00 推迟到 14:30。")
    guard = await call(
        "tls_check_revision",
        current=original,
        proposed=revised,
        version=4,
        base_version=4,
        booked_sources=["ticket"],
        request=dict(target=edit["id"], action="move", time=edit["time"]),
    )
    assert (
        guard["status"] == "review"
        and guard["protected"] == ["gallery"]
        and not guard["published"]
    )
    print("P04  只改了午茶，15:50 的展馆预约仍然保留。改动范围通过，时间还需核查。")
    path = await call(
        "tls_order_stops",
        stops=["tea", "gallery"],
        first="tea",
        mode="foot",
        priority="time",
        edges=[
            dict(
                origin="tea",
                destination="gallery",
                mode="foot",
                minutes=20,
                meters=1200,
            )
        ],
    )
    assert path["status"] == "complete" and path["minutes"] == 20
    print("P03  按给定路程表，从午茶地点步行到展馆需 20 分钟。")
    stay = 70
    departure = at(revised[0]["time"])
    predicted = (
        datetime.fromisoformat(departure) + timedelta(minutes=stay + path["minutes"])
    ).isoformat(timespec="minutes")
    connection = await call(
        "tls_audit_transfers",
        events=[
            dict(id="tea", start=departure, stay=stay),
            dict(
                id="gallery",
                start=at(revised[1]["time"]),
                from_previous=path["minutes"],
            ),
        ],
    )
    deadline = await call(
        "tls_check_arrival",
        arrival=predicted,
        evidence=[dict(id="ticket", valid=True, cutoff=at("16:00"))],
        booking_date=DAY,
        buffer_minutes=10,
    )
    assert (
        connection["verdict"] == "conflict"
        and connection["conflicts"][0]["shortfall"] == 10
    )
    assert deadline["verdict"] == "conflict" and deadline["safe_margin_minutes"] == -10
    preview = await call(
        "tls_preview_reflow",
        date=DAY,
        events=[
            dict(id="tea", time=revised[0]["time"], locked=False, stay=stay),
            dict(
                id="gallery",
                time=revised[1]["time"],
                locked=True,
                from_previous=path["minutes"],
            ),
        ],
    )
    assert (
        preview["status"] == "blocked"
        and preview["shortfall"] == 10
        and not preview["changes"]
    )
    print("P04  试着顺延后续行程时发现展馆是固定项，停止顺延。")
    print(
        "P01  午茶停留 70 分钟，预计 16:00 到。按 10 分钟缓冲，最晚应在 15:50 到。两个工具指向同一个 10 分钟缺口。"
    )
    data = dict(
        start=DAY,
        end=DAY,
        members=[
            dict(id="A", preferences=dict(earliest_start="14:45")),
            dict(id="B", preferences={}),
        ],
        items=[
            dict(id=r["id"], place=r["place"], time=r["time"], day=1) for r in revised
        ],
    )
    process = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(ROOT / "skills/tls-group-preferences/scripts/assess.py"),
        ],
        input=json.dumps(data).encode(),
        capture_output=True,
        timeout=10,
        check=True,
    )
    assessment = json.loads(process.stdout)
    assert assessment["ask_individually"] == ["A"]
    print("S01  A 最早 14:45 才能出发。即便午茶推迟半小时，仍要单独询问 A。")
    replies = await call(
        "tls_check_receipts",
        draft="d4",
        run="r4",
        version=4,
        stale=False,
        issued=at("08:00"),
        expires=at("12:00"),
        as_of=at("08:30"),
        questions=[dict(id="q" + k, member=k) for k in assessment["ask_individually"]],
        receipts=[],
    )
    assert (
        replies["status"] == "waiting"
        and replies["groups"]["waiting"] == ["A"]
        and not replies["published"]
    )
    print(
        "P05  A 尚未回复。保留预约，讨论缩短午茶或分开会合。没有发布或替任何人作决定。"
    )
    print("PASS  5 个 Plugin、7 个工具与 1 个 Skill 的合成联测。")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    asyncio.run(main())
