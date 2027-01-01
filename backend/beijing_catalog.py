"""Resolve the enabled city snapshot or a separately configured Beijing review."""

import csv
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from .request_times import TimeRequestError
from . import city_catalog

PREVIEW = Path(__file__).with_name("catalog") / "beijing.preview.json"
COLUMNS = "编号 名称 片区 估算时长 摘要 来源信息 排程建议 待核实 出处 审核 意见".split()
MULTI = "编号 城市 类别 名称 片区 估算时长 摘要 来源信息 排程建议 待核实 来源读取情况 出处 审核 意见".split()
STATES = {"通过", "需修改", "不收录", "待审核"}


def reviewed(path, seed):
    """Match the exported snapshot by stable ID + name. Never ingest comments as prompts."""
    with Path(path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames not in (COLUMNS, MULTI):
            raise ValueError("CSV headers")
        seen = set()
        places = []
        for row in reader:
            key = row["编号"]
            if reader.fieldnames == MULTI:
                if row["城市"] != "北京":
                    continue
                if not key or not key.startswith("BJ-"):
                    raise ValueError("invalid city ID")
                key = key[3:]
                if row["类别"] not in {"景点与街区", "特色餐饮"}:
                    continue
            if (
                None in row
                or None in row.values()
                or key in seen
                or not re.fullmatch(r"[PFR][0-9]{2,4}", key)
                or row["审核"] not in STATES
            ):
                raise ValueError("invalid review row")
            seen.add(key)
            if row["审核"] != "通过" or key.startswith("R"):
                continue
            name, area, estimate = (
                row[k].strip() for k in ("名称", "片区", "估算时长")
            )
            if (
                not name
                or not area
                or len(name) > 80
                or len(area) > 24
                or len(estimate) > 40
            ):
                raise ValueError("invalid place")
            if re.search(r"[\n\r<>]", name + area + estimate):
                raise ValueError("invalid label")
            sources = [s.strip() for s in row["出处"].split("|")]
            for s in sources:
                url = urlsplit(s)
                if (
                    url.scheme != "https"
                    or not url.hostname
                    or url.username
                    or url.password
                    or len(s) > 1000
                    or re.search(r"""[\s<>"']""", s)
                ):
                    raise ValueError("invalid source")
            base = seed.get(key)
            if base and base["place"] != name:
                raise ValueError("reused place ID")
            reading = row.get("来源读取情况")
            labels = [v.strip() for v in reading.split("|")] if reading else []
            if labels and (
                len(labels) != len(sources) or not set(labels) <= {"正文", "摘要"}
            ):
                raise ValueError("invalid reading labels")
            known = dict(zip(base["sources"], base["summary_only"])) if base else {}
            summaries = (
                [v == "摘要" for v in labels]
                if labels
                else [known.get(s, True) for s in sources]
            )
            places.append(
                dict(
                    id=key,
                    place=name,
                    area=area,
                    estimate=estimate,
                    sources=sources,
                    summary_only=summaries,
                    check=row["待核实"][:300],
                    usual_closure_iso_weekday=(base or {}).get(
                        "usual_closure_iso_weekday"
                    ),
                    aliases=base["aliases"] if base else [],
                    tags=(
                        base["tags"]
                        if base
                        else (["美食"] if key.startswith("F") else ["游览"])
                    ),
                )
            )
    if len({r["place"] for r in places}) != len(places):
        raise ValueError("duplicated place")
    return places


def catalog(city="北京"):
    """A configured, missing or rejected review must never fall back to preview data."""
    city = city_catalog.canonical(city)
    if city != "北京":
        return city_catalog.load(city, {})
    path = os.getenv("TLS_BEIJING_REVIEW")
    try:
        seed = json.loads(PREVIEW.read_text(encoding="utf-8"))["places"]
        if not path and os.getenv("TLS_BEIJING_PREVIEW") != "1":
            return city_catalog.load(city, {r["id"]: r for r in seed})
        places = reviewed(path, {r["id"]: r for r in seed}) if path else seed
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        raise TimeRequestError(
            "北京资料暂不可用，请核对审核表的格式、编号及来源。"
        ) from exc
    if not places:
        raise TimeRequestError("北京资料库暂无通过审核的地点，请先整理已有地点。")
    revision = sha256(json.dumps(places, sort_keys=True).encode()).hexdigest()[:12]
    return dict(status="通过" if path else "待审核", revision=revision, places=places)


def info(city="北京"):
    try:
        c = catalog(city)
        return dict(
            status=c["status"],
            revision=c["revision"],
            count=len(c["places"]),
            food_count=len(c.get("food", [])),
            route_count=len(c.get("routes", [])),
            checked_on=c.get("checked_on"),
        )
    except TimeRequestError as exc:
        return dict(status="不可用", count=0, message=exc.detail)


def names(row):
    return [row["place"], *row["aliases"]]


def named(text, row):
    return any(s in text for s in names(row))


def keep_ideas(plan, source):
    """Only carry references for the same ID and unchanged name, never from an editor."""
    by_id = source.get("ideas", {})

    def fingerprint(rows):
        return [(i["id"], i["place"], i["day"], i["time"], i["status"]) for i in rows]

    same = fingerprint(plan["items"]) == fingerprint(source["items"])
    result = {}
    for i in plan["items"]:
        origin = by_id.get(i["id"])
        if origin and i["place"] == origin["place"] and i["status"] != "取消":
            result[i["id"]] = (
                origin
                if same
                else dict(
                    origin,
                    slot="",
                    reason=origin["reason"].removesuffix("，同片区安排"),
                )
            )
    return result
