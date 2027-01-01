"""Opt-in public references only. No user text, dates, locations or credentials sent."""

import math
import re
from datetime import date
from functools import lru_cache
from threading import Lock
from time import monotonic
import httpx
from bs4 import BeautifulSoup
from .domain import now
from .receipts import clean_time

VISIT = "https://www.dpm.org.cn/Visit.html"
RESERVE = "https://www.dpm.org.cn/subject_booking/"
ROUTING = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/"
# The reviewed public demo points from backend/demo.py, not a user's coordinates.
PUBLIC_POINTS = {"故宫博物院": "116.3972,39.9163", "景山公园": "116.3967,39.9250"}
LOCK = Lock()
LAST_CALL = {}


@lru_cache(maxsize=12)
def _load(url, window):
    key = ROUTING if url.startswith(ROUTING) else url
    current = monotonic()
    if current - LAST_CALL.get(key, -10) < 1.1:
        raise ValueError("rate limit")
    LAST_CALL[key] = current
    response = httpx.get(
        url,
        timeout=10,
        headers={"User-Agent": "Tonglushu-local-QA/0.1 (public landmark research)"},
    )
    response.raise_for_status()
    return response.content, now()


def fetch(url):
    # Bound to fixed hosts and paths. Cache for a 15-minute window.
    with LOCK:
        current = monotonic()
        return _load(url, int(current // 900))


def venue(guide, booking, day):
    dt = date.fromisoformat(day)
    season = "旺" if 4 <= dt.month <= 10 else "淡"
    span = "每年4月1日至10月31日" if season == "旺" else "每年11月1日至来年3月31日"
    hhmm = r"([0-9]{1,2}:[0-9]{2})"
    match = re.search(
        span
        + "采用"
        + season
        + "季开放时间开放入馆时间[:：]"
        + hhmm
        + "停止入馆时间[:：]"
        + hhmm
        + ".{0,80}?闭馆时间[:：]"
        + hhmm,
        guide,
    )
    if (
        not match
        or not re.search("除法定节假日外.{0,30}周一全天闭馆", guide)
        or "须实名预约参观" not in booking
    ):
        raise ValueError("official rules unavailable")
    opens, cutoff, closes = map(clean_time, match.groups())
    if not opens or not opens < cutoff < closes:
        raise ValueError("invalid hours")
    return dict(
        opens=opens,
        cutoff=cutoff,
        closes=closes,
        reservation_required=True,
        check_monday=dt.weekday() == 0,
        source=VISIT,
        reservation_source=RESERVE,
        warning="常规规则，周一通常闭馆。请另核对节假日、临时公告、余票和预约时段。",
    )


def walk(data):
    routes = (
        data.get("routes")
        if isinstance(data, dict) and data.get("code") == "Ok"
        else None
    )
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        raise ValueError("route unavailable")
    seconds = routes[0].get("duration")
    if type(seconds) not in (int, float) or not 0 < seconds <= 86400:
        raise ValueError("unknown duration")
    return dict(
        transit_minutes=math.ceil(seconds / 60),
        source="OSRM / FOSSGIS · © OpenStreetMap contributors",
        attribution="https://www.openstreetmap.org/copyright",
        fix_map="https://www.openstreetmap.org/fixthemap",
        warning="示例地标点间步行估算，不是入口到入口的实测时间。请另核对出口、排队和临时封路。",
    )


def plain(content):
    return "".join(BeautifulSoup(content, "html.parser").stripped_strings)


def lookup(kind, destination, origin=None):
    import json

    base = dict(status="unknown", id=destination["id"], date=destination["date"])
    name = destination["place"]
    try:
        if not base["date"]:
            return dict(base, warning="请先核对日期")
        if kind == "venue" and name == "故宫博物院":
            guide, at = fetch(VISIT)
            booking, bt = fetch(RESERVE)
            result = venue(plain(guide), plain(booking), base["date"])
            result.update(queried_at=at, reservation_queried_at=bt)
        elif (
            kind == "walk"
            and origin
            and origin["date"] == base["date"]
            and name in PUBLIC_POINTS
            and origin["place"] in PUBLIC_POINTS
            and name != origin["place"]
        ):
            url = (
                ROUTING
                + PUBLIC_POINTS[origin["place"]]
                + ";"
                + PUBLIC_POINTS[name]
                + "?overview=false&steps=false"
            )
            raw, at = fetch(url)
            result = walk(json.loads(raw))
            result.update(queried_at=at, from_source_id=origin["id"], url=url)
        else:
            return dict(base, warning="未核实，当前无适用的公开来源")
        return {**base, **result, "status": "advisory"}
    except (httpx.HTTPError, ValueError):
        return dict(base, warning="查询失败或来源格式已变，请人工核实")
