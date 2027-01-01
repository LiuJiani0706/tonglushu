"""Conservative local layout parsing. Treat OCR observations as untrusted data."""

from datetime import date
import re
import unicodedata

from .receipts import DATE, TIME, PII, candidates, clean_date, clean_time, parse_lines

MONTH_DAY = re.compile(r"(?<![0-9])([01]?[0-9])(?:月|-)([0-3]?[0-9])日?")
ROOM = re.compile("酒店|公寓|宾馆|客栈|民宿|旅馆|饭店")
AIRPORT = re.compile(r"[\u4e00-\u9fff()·]{2,30}机场(?:T[1-9][A-Z]?)?")
SOURCE = "本机识别，待核对"


def month_day(s):
    if DATE.search(s):
        return ""
    m = MONTH_DAY.search(s)
    if m:
        try:
            return date(2000, *map(int, m.groups())).strftime("%m-%d")
        except ValueError:
            pass
    return ""


def times(s):
    return [clean_time(m[0]) for m in TIME.finditer(s)]


def first_date(s):
    m = DATE.search(s)
    return clean_date(m[0]) if m else ""


def english_legs(rows):
    starts = [i for i, (_, _, v) in enumerate(rows) if v.lower() == "from"]
    legs = []
    for i, end in zip(starts, starts[1:] + [len(rows)]):
        y, x, _ = rows[i]
        section = rows[i:end]
        station = next(
            (
                v
                for a, b, v in section
                if 0 < a - y < 0.04
                and abs(b - x) < 0.08
                and re.fullmatch(r"[A-Za-z-]{2,24}", v)
                and v.lower() not in ("name", "from", "to", "boarding")
            ),
            "",
        )
        clocks = [
            clean_time(v)
            for a, b, v in section
            if b < 0.42 and 0.02 < a - y < 0.16 and TIME.fullmatch(v)
        ]
        dates = [
            first_date(v)
            for a, b, v in section
            if b < 0.45
            and DATE.fullmatch(v)
            and any(
                t.lower() == "boardingdate" and 0 <= a - c < 0.04 for c, _, t in section
            )
        ]
        legs.append(
            dict(
                place=station,
                date=dates[0] if len(dates) == 1 else "",
                time=clocks[0] if len(clocks) == 1 else "",
            )
        )
    return legs


def parse_observations(observations):
    rows = []
    for o in observations:
        s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", o["text"]))
        if (
            not s
            or PII.search(s)
            or re.search(
                "推荐|下单|支付|交易|取件|付款|退款|乘机人|入住人|预订人|退订|免费取消|出票时间",
                s,
            )
        ):
            continue
        if o["confidence"] < 0.5 and not (
            times(s)
            or month_day(s)
            or first_date(s)
            or re.search("入住|房型|间.*间", s)
            or s.lower() == "from"
        ):
            continue
        rows.append((o["y"], o["x"], s))
    rows.sort()
    body = "\n".join(s for _, _, s in rows)
    # Explicit labels take precedence for simple single-document forms.
    simple = parse_lines([s for _, _, s in rows if not DATE.fullmatch(s)])
    raw = {}
    hint = ""
    window = []
    warnings = []
    legs = []
    if (
        "train" in body.lower()
        and "boardingdate" in body.lower()
        and "from" in body.lower()
    ):
        legs = english_legs(rows)
        raw["ticket_type"] = "火车票"
        if len(legs) == 1:
            raw.update(legs[0])
        else:
            warnings.append("可能包含多段车程，请按段核对后分别添加")
    elif "boardingdate" in body.lower() and "ticket" in body.lower():
        labels = [y for y, x, s in rows if "boardingdate" in s.lower()]
        nearby = [s for y, x, s in rows if any(abs(y - a) < 0.07 for a in labels)]
        raw["date"] = next((first_date(s) for s in nearby if first_date(s)), "")
        window = next((times(s) for s in nearby if len(times(s)) == 2), [])
        warnings.append("请核对票种和上车地点")
    elif "发车时间" in body and re.search("检票|车票|经停站", body):
        raw["ticket_type"] = "火车票"
        y, _, text = next(r for r in rows if "发车时间" in r[2])
        raw["date"] = first_date(text)
        pairs = [
            (a, b, s)
            for a, b, s in rows
            if a < y
            and b < 0.4
            and TIME.fullmatch(s)
            and any(
                abs(a - c) < 0.025 and d > 0.6 and TIME.fullmatch(t) for c, d, t in rows
            )
        ]
        if len(pairs) == 1:
            a, b, s = pairs[0]
            raw["time"] = clean_time(s)
            raw["place"] = next(
                (
                    v
                    for c, d, v in rows
                    if a < c < min(y, a + 0.12)
                    and abs(b - d) < 0.1
                    and re.fullmatch(r"[\u4e00-\u9fff]{1,14}站", v)
                ),
                "",
            )
    elif "航班" in body and ("机场" in body or "单程" in body):
        raw["ticket_type"] = "机票"
        airports = [(y, s) for y, x, s in rows if AIRPORT.fullmatch(s)]
        if airports:
            y, place = airports[0]
            raw["place"] = place
            dates = [
                s
                for a, b, s in rows
                if 0 < y - a < 0.08 and b < 0.46 and (month_day(s) or first_date(s))
            ]
            if dates:
                raw["date"] = first_date(dates[-1])
                hint = month_day(dates[-1])
            clocks = [
                clean_time(s)
                for a, b, s in rows
                if -0.018 < a - y < 0.048 and b < 0.24 and TIME.fullmatch(s)
            ]
            if len(set(clocks)) == 1:
                raw["time"] = clocks[0]
            elif clocks:
                warnings.append("起飞时刻不唯一，请核对航班变更")
        else:
            for _, _, s in rows:
                if "至" in s and month_day(s) and len(times(s)) == 2:
                    hint = month_day(s)
                    raw["time"] = times(s)[0]
                    break
    elif (
        ("入住" in body and re.search("离店|退房|房型|间|晚", body))
        or (
            ROOM.search(body)
            and sum(bool(month_day(s) and times(s)) for _, _, s in rows) == 2
        )
    ) and not re.search("出发站|起飞机场|入园|场馆", body):
        raw.update(ticket_type="酒店", place=simple["place"])
        for y, x, s in rows:
            s = s.strip(">?›»〈〉")
            if "(" in s and ")" not in s:
                tail = next(
                    (
                        v
                        for a, b, v in rows
                        if 0 < a - y < 0.04 and abs(b - x) < 0.05 and v.endswith("店)")
                    ),
                    "",
                )
                if not tail:
                    continue
                s += tail
            if s.count("(") != s.count(")"):
                continue
            if x > 0.5 or raw["place"] or not 4 <= len(s) <= 40:
                continue
            if (
                (ROOM.search(s) or s.endswith("店)"))
                and re.fullmatch(r"[\u4e00-\u9fff·()A-Za-z]{4,40}", s)
                and not re.search(
                    "入住|离店|预订|联系|酒店信息|酒店详情|评价|接送|查看|附近|前台|办理|规则|确认|政策|房型|安排",
                    s,
                )
            ):
                raw["place"] = s
        stays = [
            s
            for y, x, s in rows
            if x < 0.45 and times(s) and "入住" in s and "退房" not in s
        ]
        if len(stays) == 1:
            window = times(stays[0])
        elif not stays:
            for _, _, s in rows:
                if "入住时间" in s and "退房" in s:
                    window = times(s.split("入住时间")[-1].split("退房")[0])
                    break
            same_column = [
                s
                for y, x, s in rows
                if x < 0.4 and month_day(s) and len(times(s)) == 1 and "入住" not in s
            ]
            if not window and len(same_column) == 2:
                window = times(same_column[0])
        if len(window) == 1:
            raw["time"] = window.pop()
        dates = [
            s
            for y, x, s in rows
            if x < 0.45
            and month_day(s)
            and re.search(r"当地时间|晚|周|星期|日\(|日.*:", s)
            and "离店" not in s
            and "退房" not in s
        ]
        if dates:
            hint = month_day(dates[0])
        raw["date"] = next(
            (first_date(s) for _, _, s in rows if "入住" in s and first_date(s)),
            simple["date"] if "酒店名称" in body else "",
        )
    elif simple["ticket_type"] and re.search(
        "起飞|出发站|车站|酒店名称|酒店名|入住时间|场馆|入场|预约地点|参观|景点|乘车|开车时间|入园",
        body,
    ):
        raw = simple
    if window:
        warnings.append("识别到时段，请确认具体时刻和是否跨日")
    if hint and not raw.get("date"):
        warnings.append("只有月日，请补充年份")
    result = candidates(raw, SOURCE)
    result.update(
        date_hint=hint if not result["date"] else "",
        time_window=window,
        warnings=warnings,
        segments=legs if len(legs) > 1 else [],
    )
    return result
