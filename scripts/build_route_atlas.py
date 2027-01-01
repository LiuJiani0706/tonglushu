"""Build a versioned offline table from public OSM points. No trip data or periodic calls."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import time

import httpx

DIR = Path(__file__).resolve().parents[1] / "backend/catalog"
SOURCE = DIR / "route_points.json"
POINTS = json.loads(SOURCE.read_bytes())["points"]
ISLAND = {"HZ-P05", "XM-P01", "XM-P02", "XM-P03", "XM-P04"}


def table(folder, city, profile, nodes, online):
    coords = ";".join(
        f"{p['longitude']:.6f},{p['latitude']:.6f}" for p in nodes.values()
    )
    url = f"https://routing.openstreetmap.de/routed-{profile}/table/v1/{profile}/{coords}?annotations=distance,duration"
    file = folder / f"{city}-{profile}.json"
    meta = file.with_suffix(".meta")
    if online and not file.exists():
        time.sleep(2)
        response = httpx.get(
            url,
            timeout=95,
            headers={"User-Agent": "Tonglushu-local-QA/0.1 (public landmark research)"},
        )
        print(city, profile, response.status_code, len(response.content), flush=True)
        response.raise_for_status()
        if response.json().get("code") != "Ok":
            raise ValueError("No table")
        file.write_bytes(response.content)
        meta.write_text(
            json.dumps(
                dict(
                    url=url,
                    at=datetime.now(timezone.utc).isoformat(),
                    sha256=sha256(response.content).hexdigest(),
                    order=list(nodes),
                ),
                indent=2,
            )
        )
    info = json.loads(meta.read_bytes())
    if (
        url != info["url"]
        or list(nodes) != info["order"]
        or sha256(file.read_bytes()).hexdigest() != info["sha256"]
    ):
        raise ValueError("Changed points or response")
    data = json.loads(file.read_bytes())
    result = {}
    keys = list(nodes)
    for i, origin in enumerate(keys):
        if origin == "BJ-P01":
            continue
        origin = origin.removesuffix("/exit")
        for j, dest in enumerate(keys):
            if dest.endswith("/exit") or dest == origin:
                continue
            if (dest in ISLAND or origin in ISLAND) and not (
                city == "XM" and {dest, origin} <= ISLAND
            ):
                continue
            d = data["distances"][i][j]
            t = data["durations"][i][j]
            gaps = [data["sources"][i]["distance"], data["destinations"][j]["distance"]]
            if any(
                type(x) not in (int, float) or not math.isfinite(x) or x <= 0
                for x in (d, t)
            ):
                continue
            if any(not (0 <= x <= (200 if profile == "foot" else 350)) for x in gaps):
                continue
            if (profile == "foot" and (d > 30000 or d / t > 2.5)) or (
                profile == "car" and d / t > 45
            ):
                continue
            result[origin + ">" + dest] = [
                math.ceil(d),
                math.ceil(t),
                *map(math.ceil, gaps),
            ]
    print(
        city,
        profile,
        "usable",
        len(result),
        "snap distances over 40m",
        [
            (k, round(v["distance"]))
            for k, v in zip(keys, data["sources"])
            if v["distance"] > 40
        ],
        flush=True,
    )
    return dict(at=info["at"], sha256=info["sha256"], legs=result)


def build(folder, online=False):
    folder.mkdir(exist_ok=True, parents=True)
    cities = sorted({k[:2] for k in POINTS})
    tables = {}
    for city in cities:
        for mode in ("foot", "car"):
            nodes = {
                k: v["point"]
                for k, v in POINTS.items()
                if k.startswith(city + "-")
                and not (k == "HZ-P05" or (mode == "car" and k in ISLAND))
            }
            for k in list(nodes):
                if "exit" in POINTS[k]:
                    nodes[k + "/exit"] = POINTS[k]["exit"]
            tables[city + "/" + mode] = table(folder, city, mode, nodes, online)
    atlas = dict(
        source="OSRM / FOSSGIS · © OpenStreetMap contributors",
        license="https://opendatacommons.org/licenses/odbl/1-0/",
        points_sha256=sha256(SOURCE.read_bytes()).hexdigest(),
        tables=tables,
    )
    return (
        json.dumps(atlas, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        + "\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument(
        "--online",
        action="store_true",
        help="One-time local research only. Reuse an existing response folder.",
    )
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    text = build(args.folder, args.online)
    path = DIR / "route_atlas.json"
    if args.check:
        if path.read_text() != text:
            raise SystemExit("atlas mismatch")
    else:
        path.write_text(text)
