"""Local routing over a pinned, directed OSRM snapshot. No personal data leaves the app."""

from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import math
import re

from .city_catalog import CITIES, canonical
from .request_times import TimeRequestError
from .timing import applicable

DIR = Path(__file__).with_name("catalog")
MODES = {
    "auto": "自动",
    "foot": "步行",
    "car": "驾车",
    "transit": "公共交通",
    "bike": "骑行",
    "mixed": "多种交通",
}
ISLAND = {"XM-P01", "XM-P02", "XM-P03", "XM-P04"}
SOURCE = "OSRM / FOSSGIS · © OpenStreetMap contributors"
CREDIT = "https://www.openstreetmap.org/copyright"
FIX = "https://www.openstreetmap.org/fixthemap"


@lru_cache(maxsize=1)
def atlas():
    try:
        raw = (DIR / "route_points.json").read_bytes()
        data = json.loads((DIR / "route_atlas.json").read_bytes())
        if data["points_sha256"] != sha256(raw).hexdigest():
            return {}, {}
        return json.loads(raw)["points"], data["tables"]
    except (OSError, ValueError, TypeError, KeyError):
        return {}, {}


def options(text, choice="", limits=""):
    """Read transport requests independently from the sightseeing themes."""
    if not isinstance(choice, str) or (choice and choice not in MODES):
        raise TimeRequestError("请选择可识别的出行方式。")
    text = text.replace("步行街", "街").replace("不想走回头路", "少绕路")
    text = re.sub(r"打(?:个|辆|一辆|一台|台)车", "打车", text)
    if re.search(r"改成|改为|换成|还是", text):
        tail = re.split("改成|改为|换成|还是", text)[-1]
        if re.search("步行|徒步|走路|自驾|打车|地铁|公交|骑行", tail):
            text = tail
    slow = bool(
        re.search(
            "少走|腿脚|老人|长辈|爸妈|轮椅|推车|走不动|不想多走|膝盖|行动不便",
            text + limits,
        )
    )
    if not choice:
        clean = re.sub(
            r"(?:不想|不要|别|不|避免|拒绝)(?:坐|搭|乘|用)?(地铁|公交车?|公共交通|骑车|骑行|自行车)",
            "",
            text,
        )
        if re.search(r"地铁|公交|公共交通|巴士", clean):
            choice = "transit"
        elif re.search("骑车|骑行|单车|自行车", clean):
            choice = "bike"
        elif re.search(
            r"(?:不想|不要|不坐|别|不|避免)(?:再|坐|用)?(?:打车|打的|叫车|自驾|开车|坐车|出租车|网约车|驾车)",
            text,
        ):
            choice = "foot"
        elif re.search(
            r"(?:不想|不|不要|不能|别)(?:走路|步行)|打车|打的|叫车|出租车|网约车|驾车|自驾|开车|坐车|滴滴",
            text,
        ):
            choice = (
                "auto"
                if re.search("远了|远的|远就|再打车|再叫车|步行和|步行加", text)
                else "car"
            )
        elif re.search(
            r"步行|徒步|走着去|走过去|全程走|走路为主|靠走|city\s*walk", text, re.I
        ):
            choice = "foot"
        else:
            choice = "auto"
    return dict(
        mode=choice,
        low_walk=slow,
        priority=(
            "distance"
            if re.search(
                "距离最短|最短距离|路程最短|最短路线|少绕路|不绕路|别绕路|最少公里",
                text,
            )
            else "time"
        ),
    )


def inherit(previous, text="", choice=""):
    parsed = options(text, choice)
    if not choice and parsed["mode"] == "auto":
        parsed["mode"] = previous["mode"]
    parsed["low_walk"] |= previous["low_walk"]
    parsed["priority"] = previous["priority"]
    return parsed


@lru_cache(maxsize=6)
def labels(city):
    from .city_catalog import load

    prefix = CITIES[city]
    points, _ = atlas()
    result = {v["place"]: k for k, v in points.items() if k[:2] == prefix}
    try:
        seed = (
            json.loads((DIR / "beijing.preview.json").read_bytes())["places"]
            if city == "北京"
            else []
        )
        rows = load(city, {r["id"]: r for r in seed})["places"]
    except (OSError, ValueError, TypeError, KeyError, TimeRequestError):
        return result
    for row in rows:
        key = row["seed_id"]
        if key[3] == "P" and key in points and row["place"] == points[key]["place"]:
            for alias in row["aliases"]:
                if alias not in {
                    "长城",
                    "前门",
                    "鼓楼",
                    "太古里",
                    "三塔",
                    "S湾",
                    "s湾",
                    "北海",
                }:
                    result.setdefault(alias, key)
    return result


def key_for(item, city):
    # No fuzzy lookup, no inferred store branch, no substitution of private coordinates.
    if item.get("lat") is not None or item.get("lng") is not None:
        return None
    city = canonical(city)
    return labels(city).get(item["place"].strip()) if city in CITIES else None


def connection(a, b, opt):
    points, tables = atlas()
    if not a or not b or a not in points or b not in points or a[:2] != b[:2]:
        return dict(reason="缺少匹配的公共地标，请核对具体位置")
    if a == b:
        return dict(reason="同一地标，请核对是否重复安排")
    if "HZ-P05" in (a, b) or (a in ISLAND) != (b in ISLAND):
        return dict(reason="涉及乘船，请核对码头、票面班次和候船时间")
    mode = opt["mode"]
    if mode not in {"auto", "foot", "car"}:
        return dict(reason=f"{MODES[mode]}路线待查，请核对班次或实际通行时间")
    if a in ISLAND and mode == "car":
        return dict(reason="岛内无可用驾车估算，请核对步行路线")

    def lookup(profile):
        table = tables.get(a[:2] + "/" + profile, {})
        values = table.get("legs", {}).get(a + ">" + b)
        if not values:
            return None
        meters, seconds, start_gap, end_gap = values
        if not (meters > 0 and seconds > 0):
            return None
        start = points[a].get("exit", points[a]["point"])
        end = points[b]["point"]
        return dict(
            mode=profile,
            meters=meters,
            seconds=seconds,
            minutes=math.ceil(seconds / 60),
            start_gap=start_gap,
            end_gap=end_gap,
            at=table["at"],
            origin=a,
            destination=b,
            start_label=start["label"],
            end_label=end["label"],
        )

    if mode == "auto":
        foot = lookup("foot")
        if foot and foot["meters"] <= (500 if opt["low_walk"] else 1500):
            return foot
        ride = lookup("car")
        if ride:
            return ride
        if foot and foot["meters"] <= 3000 and not opt["low_walk"]:
            return foot
    else:
        value = lookup(mode)
        if value:
            return value
    return dict(reason=f"{MODES[mode]}路段缺少可靠数据，请核对接驳方式")


def candidate_minutes(prev, next_point, opt):
    if not prev or not next_point:
        return None
    return connection(prev, next_point, opt).get("minutes")


def order_day(group, keys, opt, text, night, protected):
    """Compare complete directed routes, never treating a missing segment as free."""
    n = len(group)
    pinned = {
        j
        for j, i in enumerate(group)
        if i["time"] or i["status"] in ("已预订", "已完成") or i["id"] in protected
    }
    if n < 2 or n - len(pinned) < 2 or any(i["id"] in protected for i in group):
        return group, "保留指定时间和预约"
    mentions = sorted(
        (text.index(i["place"]), j) for j, i in enumerate(group) if i["place"] in text
    )
    order = [j for _, j in mentions]
    listed = [group[j] for j in order] + [
        v for j, v in enumerate(group) if j not in order
    ]
    fixed = re.search(
        r"按(?:照)?(?:我写的|我说的|这个|原来|原|给出|列出|上述|以下)?顺序|依次|不要改顺序|顺序不变|别调换|不要调换|→|然后去|接着去|再去|再到|再逛",
        text,
    )
    if fixed:
        remaining = iter(
            i
            for i in listed
            if not i["time"] and i["status"] not in ("已预订", "已完成")
        )
        return [i if j in pinned else next(remaining) for j, i in enumerate(group)], (
            "保留指定时间和顺序" if pinned else "保留指定顺序"
        )
    if n > 7:
        return group, "地点较多，保留原顺序"
    first = last = None
    for pos, j in mentions:
        before = text[max(0, pos - 10) : pos]
        after = text[pos + len(group[j]["place"]) :]
        if re.search(
            r"(?:先|第一站|首先|起点)(?:安排在|放在|是|到|去|看|逛|选|从)?\s*$", before
        ) or re.match("出发|开始", after):
            first = j
        if re.search(
            r"(?:最后|最后一站|终点)(?:安排在|放在|是|到|去|看|逛|选)?\s*$", before
        ) or re.match("收尾|结束", after):
            last = j

    def allowed(seq):
        if any(seq[j] != j for j in pinned):
            return False
        if first is not None and seq[0] != first:
            return False
        if last is not None and seq[-1] != last:
            return False
        # A requested sequence takes priority over inferred meal and night slots.
        tags = [
            (group[j]["id"] in night, (keys[j] or "")[3:4] == "F")
            for j in seq
            if j not in (first, last) and j not in pinned
        ]
        return tags == sorted(tags)

    if not all(keys) or len(set(keys)) != n:
        return group, "部分地点待定位，保留原顺序"
    graph = {
        (a, b): connection(keys[a], keys[b], opt) for a, b in permutations(range(n), 2)
    }
    best = None
    best_seq = None
    fallback = None
    for seq in permutations(range(n)):
        if not allowed(seq):
            continue
        if fallback is None:
            fallback = seq
        legs = [graph[pair] for pair in zip(seq, seq[1:])]
        if any("meters" not in v for v in legs):
            continue
        seconds = sum(v["seconds"] for v in legs)
        meters = sum(v["meters"] for v in legs)
        # Auto mode discourages very short car hops. This cost is never shown as travel time.
        if opt["mode"] == "auto":
            seconds += 480 * sum(v["mode"] == "car" for v in legs)
        cost = (meters, seconds) if opt["priority"] == "distance" else (seconds, meters)
        if best is None or cost < best:
            best = cost
            best_seq = seq
    if best_seq is None:
        return [group[j] for j in fallback or range(n)], "路线待核实，按已有安排"
    if pinned:
        return [group[j] for j in best_seq], "保留预约，比较其余路程"
    return [group[j] for j in best_seq], (
        "已按路程比较顺序" if opt["priority"] == "distance" else "已按耗时比较顺序"
    )


def ordered(rows, city, opt, text, night, protected):
    reasons = {}
    result = []
    for d, group in groups(rows).items():
        keys = [key_for(i, city) for i in group]
        new, reason = order_day(group, keys, opt, text, night, protected)
        reasons[str(d)] = reason
        result.extend(new)
    return result, reasons


def existing(plan, t, run):
    """Keep edits and published order unless route optimization was explicitly requested."""
    city = canonical(t["destination"])
    previous = t.get("published") or {}
    rows = plan["items"]
    if city not in CITIES or not (
        previous.get("routing") or any(key_for(i, city) for i in rows)
    ):
        return
    raw = run["request"]
    limits = " ".join(
        str((m.get("preferences") or {}).get("limits", ""))
        for m in t["members"]
        if m.get("active")
    )
    opt = (
        inherit(previous["routing"], raw)
        if previous.get("routing")
        else options(raw, limits=limits)
    )
    reasons = {}
    optimize = re.search(
        "顺路|不绕路|别绕路|回头路|优化路线|优化顺序|路程最短|最短距离|耗时最短|重新排序|规划路线|按距离",
        raw,
    )
    if (
        optimize
        and not run.get("target_item_id")
        and not any(i["status"] == "取消" for i in rows)
    ):
        protected = set(previous.get("periods", {}))
        if re.search("早上|上午|中午|下午|傍晚|晚上", raw):
            protected.update(i["id"] for i in rows)
        night = {
            k for k, v in previous.get("ideas", {}).items() if v.get("slot") == "晚上"
        }
        plan["items"], reasons = ordered(rows, city, opt, raw, night, protected)
    if previous.get("ideas"):
        from .beijing_catalog import keep_ideas

        plan["ideas"] = keep_ideas(plan, previous)
    plan["routing"] = describe(plan, t, opt, reasons)


def groups(items):
    result = defaultdict(list)
    for i in sorted(items, key=lambda i: (i["day"], i["time"] or "99:99")):
        if i["status"] != "取消":
            result[i["day"]].append(i)
    return result


def estimate_min(idea):
    estimate = idea.get("estimate", "")
    number = re.match(r"(\d+(?:\.\d+)?)", estimate)
    if not number:
        return None
    return math.ceil(float(number[1]) * (60 if "小时" in estimate else 1))


def describe(plan, t, opt, reasons=None):
    """Always rebuild adjacency on edits. Keep user-confirmed transit ahead of estimates."""
    city = canonical(t["destination"])
    legs = {}
    days = {}
    linked = applicable(plan["items"], t["materials"], t["start"])
    for day, items in groups(plan["items"]).items():
        if len(items) < 2:
            continue
        dt = (
            (date.fromisoformat(t["start"]) + timedelta(days=day - 1)).isoformat()
            if t["start"]
            else ""
        )
        edges = []
        for a, b in zip(items, items[1:]):
            origin = key_for(a, city)
            dest = key_for(b, city)
            edge = connection(origin, dest, opt)
            prior = {s["id"] for s in linked[a["id"]] if s.get("date")}
            times = {
                s["transit_minutes"]
                for s in linked[b["id"]]
                if s.get("from_source_id") in prior
                and s.get("from_place") == a["place"]
                and s.get("date")
                and s.get("transit_minutes")
            }
            if times:
                # A confirmed travel duration has no implied transport mode or distance.
                edge = (
                    dict(mode="confirmed", minutes=next(iter(times)))
                    if len(times) == 1
                    else dict(reason="已确认的路程耗时不一致，请核对来源")
                )
            edge.update(from_id=a["id"], to_id=b["id"], day=day, date=dt)
            idea = plan.get("ideas", {}).get(a["id"], {})
            if idea.get("seed_id") == origin and origin:
                edge["visit_min"] = estimate_min(idea)
            legs[b["id"]] = edge
            edges.append(edge)
        days[str(day)] = dict(
            reason=(reasons or {}).get(str(day), "按当前顺序核对"),
            minutes=sum(e.get("minutes", 0) for e in edges),
            meters=sum(e.get("meters", 0) for e in edges),
            missing=sum("minutes" not in e for e in edges),
            no_distance=sum("meters" not in e for e in edges),
            count=len(edges),
            date=dt,
        )
    return dict(**opt, days=days, legs=legs, source=SOURCE)


def label(edge):
    if "reason" in edge:
        return "待核实 · " + edge["reason"]
    if edge["mode"] == "confirmed":
        return f"已确认路程 {edge['minutes']} 分钟"
    return f"{MODES[edge['mode']]}约 {edge['meters']} 米 · {edge['minutes']} 分钟"


def summary(day):
    if day["missing"] == day["count"]:
        return "路程待核实"
    distance = "" if day["no_distance"] else str(day["meters"]) + " 米 · "
    return (
        ("已知路段" if day["missing"] else "站间合计")
        + f"约 {distance}{day['minutes']} 分钟"
        + (f" · {day['missing']} 段待核" if day["missing"] else "")
    )
