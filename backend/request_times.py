"""Resolve dates, periods and exact times separately against named stops."""

from datetime import date, timedelta
import re
from unicodedata import normalize

from fastapi import HTTPException


class TimeRequestError(HTTPException):
    """Only application-authored guidance may cross the workflow boundary."""

    def __init__(self, detail):
        super().__init__(409, detail)


_NUM = r"0-9零〇一二两三四五六七八九十"
_CLOCK = re.compile(
    r"(?<![0-9])([0-9]+)\s*:\s*([0-9]+)(?![0-9])|"
    rf"(?<![{_NUM}])(?!(?<!傍晚)(?<=[早晚多少轻松快慢留近远好吃喝])一点)"
    rf"(?P<hour>[{_NUM}]+)\s*(?:点钟?|时(?!间|长))"
    rf"(?:\s*(?P<minute>半|一刻|三刻|[{_NUM}]+\s*分?))?"
)
_CHANGE = re.compile(
    r"\s*,?\s*(?:调整|改|更改|修改|换|调|移)(?:为|到|成|至)?\s*(?:上午|下午|晚上)?\s*"
)
_DATE = re.compile(
    r"(?<![\d:])(?:(\d{4})\s*[年./-]\s*)?(\d{1,2})\s*[月./-]\s*"
    r"(\d{1,2})(?:\s*[日号])?(?![\d:])|"
    r"(?<![第\d:])(\d{1,2})\s*[日号](?!线|楼|门|口|站|车|航|房|厅|桌|院)"
)
_CALENDAR_NUMBER = re.compile(
    rf"([〇零一二三四五六七八九十两]+)\s*(年|月(?=\s*[{_NUM}])|号(?!线|楼|门|口|站|车|航|房|厅|桌|院)|日)"
)
_DAYS = "一二三四五六七八九十"
_DAY = re.compile(
    r"第\s*([0-9]{1,3}|[一二三四五六七八九十两]{1,3})\s*[天日]|"
    r"(?<![a-zA-Z])(?i:d(?:ay)?)\s*(\d{1,3})(?![a-zA-Z0-9]|次)|首日|头一天|最后一天"
)
_RELATIVE_DAY = re.compile(
    r"今天|今日|明天|明日|后天|次日|隔天|翌日|明早|明晚|今晚|"
    r"(?:周|星期|礼拜)[一二三四五六日天]|周末"
)
_PERIOD = re.compile(r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上")
_BREAK = re.compile(r"[,。;、\n!?]")
_CLAUSES = re.compile(r"([^,。;、\n!?]+)([,。;、\n!?]*)")
_UNCERTAIN = re.compile(
    r"不要|不用|不想|不能|不早于|不晚于|不超过|最早|最晚|之前|之后|以前|以后|左右|大约|"
    r"截止|停止入场|闭馆|开馆|营业|(?<!预)约\s*\d|或|任选|[~～]|"
    r"改回原|不改|别改|放弃|不去|\d:\d{2}\s*(?:前(?!往)|后|起|以内|以外)|"
    r"\d:\d{2}\s*[-–—多]|差一刻|\d:\d{2}:|\d:\d{2}\s*(?:到|至)\s*\d"
)
_AMBIGUOUS = (
    "请给出一个明确的目标时刻，例如“改为 16:00”。时间范围和备选时间请先选定一个。"
)


def normalized(text):
    return normalize("NFKC", text or "").strip()


def _period(context):
    periods = set(_PERIOD.findall(context))
    if len(periods) > 1:
        raise TimeRequestError("这站前后指定的时段不一致，请只写一个时段。")
    return next(iter(periods), "")


def _spoken_number(raw):
    raw = raw.strip().removesuffix("分").strip().replace("〇", "零")
    if raw in ("半", "一刻", "三刻"):
        return {"半": 30, "一刻": 15, "三刻": 45}[raw]
    if raw in ("零", "零零"):
        return 0
    if re.fullmatch(r"零[一二三四五六七八九]", raw):
        raw = raw[1:]
    if not re.fullmatch(r"[0-9]{1,2}|[一二两三四五六七八九十]{1,3}", raw):
        raise TimeRequestError(_AMBIGUOUS)
    try:
        return _day_number(raw)
    except TimeRequestError as exc:
        raise TimeRequestError(_AMBIGUOUS) from exc


def _schedule_text(text):
    """Normalize calendar numerals for parsing only. Keep the submitted wording intact."""

    def convert(match):
        number, unit = match.groups()
        if unit == "年" and len(number) == 4:
            year = number.translate(
                str.maketrans("〇零一二三四五六七八九", "00123456789")
            )
            if year.isascii():
                return year + unit
        if unit != "年" and len(number) <= 3:
            try:
                return str(_spoken_number(number)) + unit
            except TimeRequestError:
                pass
        return match[0]

    return _CALENDAR_NUMBER.sub(convert, normalized(text))


# Deliberately overlapping conversational windows. Never infer minutes from them.
_HOURS = {
    "凌晨": range(0, 7),
    "早上": range(4, 12),
    "早晨": range(4, 12),
    "上午": range(0, 12),
    "中午": range(11, 14),
    "下午": range(12, 20),
    "傍晚": range(16, 21),
    "晚上": range(17, 24),
}


def _fits_period(period, hour):
    return not period or hour in _HOURS[period]


def _clock(match, context):
    period = _period(context)
    if match["hour"]:
        hour = _spoken_number(match["hour"])
        minute = _spoken_number(match["minute"] or "0")
        if not period and 1 <= hour <= 11:
            raise TimeRequestError("请说明上午还是下午，或使用 24 小时制写明时刻。")
    else:
        if len(match[1]) > 2 or len(match[2]) != 2:
            raise TimeRequestError("时刻无效，请用 00:00 到 23:59 之间的时刻。")
        hour, minute = int(match[1]), int(match[2])
    if hour > 23 or minute > 59:
        raise TimeRequestError("时刻无效，请用 00:00 到 23:59 之间的时刻。")
    if period == "晚上" and hour == 12:
        raise TimeRequestError(
            "晚上十二点涉及跨日，请明确具体日期并使用 00:00 表示午夜。"
        )
    if period in ("下午", "晚上", "傍晚") and 1 <= hour <= 11:
        hour += 12
    elif period == "中午" and hour == 1:
        hour = 13
    elif period == "凌晨" and hour == 12:
        hour = 0
    if not _fits_period(period, hour):
        raise TimeRequestError("时段与时刻矛盾，请用 24 小时制写明目标时刻。")
    return f"{hour:02d}:{minute:02d}"


def _target_clock(text, old):
    times = list(_CLOCK.finditer(text))
    if not times:
        return None
    if _UNCERTAIN.search(_CLOCK.sub("00:00", text)):
        raise TimeRequestError(_AMBIGUOUS)
    target_start = 0
    if len(times) == 2:
        first, last = times
        if not _CHANGE.fullmatch(text[first.end() : last.start()]):
            raise TimeRequestError(_AMBIGUOUS)
        if _clock(first, text[: first.start()]) != old:
            raise TimeRequestError(
                "要求中的原时间与当前行程不一致，请核对后重新指定目标时刻。"
            )
        target_start = first.end()
    elif len(times) != 1:
        raise TimeRequestError(_AMBIGUOUS)
    return _clock(times[-1], text[target_start : times[-1].start()])


def _day_number(value):
    if value.isascii():
        return int(value)
    value = value.replace("两", "二")
    if len(value) == 1:
        return _DAYS.index(value) + 1
    if not re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        raise TimeRequestError("未能确定行程天数，请填写具体日期。")
    tens, ones = value.split("十")
    high = _DAYS.index(tens) + 1 if tens else 1
    low = _DAYS.index(ones) + 1 if ones else 0
    return high * 10 + low


def _day(text, trip):
    if not trip.get("start") or not trip.get("end"):
        raise TimeRequestError("请先确定出行日期，再指定时刻。")
    if _RELATIVE_DAY.search(text):
        raise TimeRequestError("请用旅行的第几天或具体日期指明这一天。")
    start = date.fromisoformat(trip["start"])
    length = (date.fromisoformat(trip["end"]) - start).days + 1
    days = set()
    for match in _DAY.finditer(text):
        if match[0] == "最后一天":
            days.add(length)
        elif match[1] or match[2]:
            days.add(_day_number(match[1] or match[2]))
        else:
            days.add(1)
    for year, month, day, day_only in _DATE.findall(_DAY.sub(" ", text)):
        possible = [
            n
            for n in range(1, length + 1)
            if (d := start + timedelta(days=n - 1)).day == int(day or day_only)
            and (not month or d.month == int(month))
            and (not year or d.year == int(year))
        ]
        if len(possible) != 1:
            raise TimeRequestError("要求中的日期无效或不在本次旅行内，请重新指定日期。")
        days.add(possible[0])
    if len(days) > 1 or any(n < 1 or n > length for n in days):
        raise TimeRequestError("行程天数和日期不一致或超出行程，请核对后再整理。")
    return next(iter(days), None)


def _places(text, items):
    names = {normalized(i["place"]) for i in items if i["status"] != "取消"}
    found = set()
    # Do not count the short name inside a longer place name a second time.
    for name in sorted(names, key=len, reverse=True):
        if name and name in text:
            found.add(name)
            text = text.replace(name, " ")
    return found


_KEEP = re.compile(
    r"^(?:请)?(?:保留|不动|不要动|保持原有|维持原有)|"
    r"(?:照旧|不变|不动|保持原样|维持原样|按原计划|不调整|不用改|不要改|保留)$"
)
_EDIT = re.compile(r"取消|推迟|延迟|延误|延后|推后|提前|晚点|改|调|挪|移|换")


def _unchanged(part):
    """Only omit a stand-alone preservation clause, never an edit mentioning a stop."""
    part = part.strip()
    return bool(_KEEP.search(part)) and not _EDIT.search(_KEEP.sub("", part))


def _has_schedule(text):
    return any(p.search(text) for p in (_CLOCK, _DAY, _DATE, _RELATIVE_DAY, _PERIOD))


def _timed_parts(text, trip, items):
    """Keep place-less prefixes with the next stop and a trailing time with the last stop."""
    pending, groups = [], []
    sentence_start = 0
    for part, delimiter in _CLAUSES.findall(text):
        if not part.strip() or (not _CLOCK.search(part) and _unchanged(part)):
            pass
        elif names := _places(part, items):
            groups.append((names, [*pending, part]))
            pending = []
        else:
            if (pending or _has_schedule(part)) and re.search(
                r"(?:去|前往|参观|游览|到达|逛)\s*\S+|(?:公园|博物馆|景区|酒店|车站|机场)",
                part,
            ):
                raise TimeRequestError(
                    "有一站未匹配到行程地点，请先添加该地点或写明全名。"
                )
            if _has_schedule(part):
                pending.append(part)
        # A trailing time in a completed sentence belongs to its own last stop.
        # Preserve a leading day on a line of its own if no stop occurred yet.
        if re.search(r"[。;\n!?]", delimiter):
            if pending and len(groups) > sentence_start:
                groups[-1][1].extend(pending)
                pending = []
            sentence_start = len(groups)
    if pending:
        if not groups:
            raise TimeRequestError("请写明日期或时段对应的地点全名。")
        groups[-1][1].extend(pending)
    for names, parts in groups:
        part = ",".join(parts)
        if not _has_schedule(part):
            continue
        if len(names) != 1:
            raise TimeRequestError(
                "时刻未能对应到唯一地点，请逐站写明日期、地点和目标时间。"
            )
        name = next(iter(names))
        qualifiers = part.replace(name, " ")
        if not _has_schedule(qualifiers):
            continue
        try:
            if _UNCERTAIN.search(_CLOCK.sub("00:00", qualifiers)):
                raise TimeRequestError(
                    "请写明确定的日期和时段，备选、范围或否定要求请先澄清。"
                )
            day = _day(qualifiers, trip)
            period = "" if _CLOCK.search(qualifiers) else _period(qualifiers)
        except TimeRequestError as exc:
            raise TimeRequestError(f"{name}的安排需要核对。{exc.detail}") from exc
        yield name, qualifiers, day, period


# A missing match in the itinerary is not proof that the user omitted the name.
# After removing the exact selected name, accept only time and edit language.
_SCOPE_WORDS = re.compile(
    r"麻烦|请|帮我|帮忙|我想|希望|只要|仅|只|同时|可以|谢谢|一下|稍微|"
    r"把|将|让|(?:这(?:一?个|一)?|该|本|此|选中的|所选的?)(?:站点?|地点|景点|项目)|这里|它|"
    r"原来|原定|原本|原计划|现在|新的|原|从|由|的|在|于|"
    r"开始时间|到达时间|出发时间|游览时间|时间|时刻|安排|行程|"
    r"调整|更改|修改|改|换|调|移|挪|设|定|推迟|延迟|延误|延后|推后|往后|往前|晚点|提前|取消|"
    r"出发|到达|到|去|前往|游览|参观|为|成|至|是|吧|吗|"
    r"[0-9一二三四五六七八九十两半]+\s*(?:分钟|个?小时)|[\s,。;、!?“”‘’「」《》]+"
)
_ORDINAL = re.compile(r"第\s*([0-9]{1,3}|[一二三四五六七八九十两]{1,3})\s*站|最后一站")
_PLACE_ERROR = (
    "文字中的地点与所选站点无法确认一致。请写所选站点的全名，或只写改动要求。"
)


def ordinal_stop(marker, items, day):
    """Resolve a stop before any adjustment, including fixed bookings."""
    # Match the web timeline and export, including non-editable bookings.
    # Stable ties are fine for display but cannot identify a stop unambiguously.
    ordered = sorted(
        (i for i in items if i["day"] == day),
        key=lambda i: i["time"] or "99:99",
    )
    n = _day_number(marker[1]) if marker[1] else len(ordered)
    if not 1 <= n <= len(ordered):
        raise TimeRequestError("这一天没有这个序号的站点，请核对当前行程。")
    stop = ordered[n - 1]
    if sum(i["time"] == stop["time"] for i in ordered) > 1:
        raise TimeRequestError(
            "这一天有多站时间相同或待定，请去掉序号，直接写所选地点的改动。"
        )
    return stop


def _check_ordinals(markers, items, item, day):
    if day is None and len({i["day"] for i in items}) > 1:
        raise TimeRequestError(
            "行程有多天，请写明第几天的第几站，或只写所选地点的改动。"
        )
    for marker in markers:
        if ordinal_stop(marker, items, item["day"])["id"] != item["id"]:
            raise TimeRequestError(
                "站点序号与所选地点不一致，请按改动前正式版的时间顺序核对。"
            )


def _check_scope(text, items, item, day):
    name = normalized(item["place"])
    if not name or _places(text, items) - {name}:
        raise TimeRequestError(_PLACE_ERROR)
    remaining = text.replace(name, " ")
    for pattern in (_DAY, _DATE, _PERIOD, _CLOCK):
        remaining = pattern.sub(" ", remaining)
    markers = list(_ORDINAL.finditer(remaining))
    if markers:
        _check_ordinals(markers, items, item, day)
    remaining = _ORDINAL.sub(" ", remaining)
    if _SCOPE_WORDS.sub("", remaining).strip():
        raise TimeRequestError(_PLACE_ERROR)


def scoped_clock(request, items, item, trip):
    """Verify the selected stop even for a request without an absolute time."""
    edits = []
    for part in _BREAK.split(_schedule_text(request)):
        if _unchanged(part):
            if normalized(item["place"]) in _places(part, items):
                raise TimeRequestError(
                    "要求中同时写了保留所选站点，请确认要调整的地点。"
                )
        elif part.strip():
            edits.append(part.strip())
    text = ",".join(edits)
    if not text:
        raise TimeRequestError("请说明所选站点需要的改动。")
    day = None
    if any(p.search(text) for p in (_CLOCK, _DAY, _DATE, _RELATIVE_DAY)):
        day = _day(text, trip)
        if day is not None and day != item["day"]:
            raise TimeRequestError("指定的日期与所选站点不同，请先核对日期。")
    clock = _target_clock(text, item["time"])
    _check_scope(text, items, item, day)
    if (
        not clock
        and _has_schedule(text)
        and not re.search(r"取消|推迟|延迟|延误|延后|推后|提前|往前|往后|晚点", text)
    ):
        raise TimeRequestError(
            "单站改时请指定具体时刻，如“改到下午三点”，或明确要提前、推迟多久。"
        )
    if clock and re.search(r"取消|(?:推迟|延迟|延误|晚点|提前)\s*\d+\s*分钟", text):
        raise TimeRequestError(
            "一次只指定一个动作，请明确要改到几点、移动多少分钟或取消。"
        )
    return clock


def check_requested_times(
    items, trip, request, *, fill=False, protected=(), windows=None
):
    """Fill only empty first-draft slots. Never overwrite a fact or a different proposal."""
    text = _schedule_text(request)
    if not _has_schedule(text):
        return set()
    matched = set()
    bound = set()
    sources = {
        s["id"]: s
        for s in trip.get("materials", [])
        if s.get("confirmed") and not s.get("deleted")
    }
    previous = {i["id"]: i for i in (trip.get("published") or {}).get("items", [])}
    for name, part, day, period in _timed_parts(text, trip, items):
        if "取消" in part:
            raise TimeRequestError("请分开说明取消和指定时间的要求。")
        matches = [
            i for i in items if i["status"] != "取消" and normalized(i["place"]) == name
        ]
        if len(matches) > 1 and day:
            matches = [i for i in matches if i["day"] == day]
        if len(matches) != 1:
            raise TimeRequestError("同一地点有多项安排，请逐站指定具体日期和时刻。")
        item = matches[0]
        if item["id"] in bound:
            raise TimeRequestError(
                f"{name}有多条时间要求，请合并为一次安排或分别说明。"
            )
        bound.add(item["id"])
        old = previous.get(item["id"], item)
        clock = _target_clock(part, old["time"])
        can_fill = (
            fill
            and not trip.get("published")
            and not item["time"]
            and item["status"] in {"候选", "计划"}
            and item["id"] not in protected
        )
        if day is not None and day != item["day"]:
            undated = all(
                sid in sources
                and not sources[sid].get("date")
                and not sources[sid].get("booked")
                for sid in item["source_ids"]
            )
            if can_fill and undated:
                item["day"] = day
            else:
                raise TimeRequestError(
                    f"{name}未排在指定的第 {day} 天，请核对日期和预约来源。"
                )
        if clock is None:
            if period and item["time"]:
                hour = int(item["time"][:2])
                if not _fits_period(period, hour):
                    raise TimeRequestError(
                        f"{name}要求{period}，与现有的 {item['time']} 不一致，请核对。"
                    )
            if windows is not None:
                windows[item["id"]] = period
            continue
        if can_fill:
            item["time"] = clock
        if item["time"] != clock:
            actual = item["time"] or "时间待定"
            raise TimeRequestError(
                f"{name}要求 {clock}，实际为{actual}。请核对要求和预约后重试。"
            )
        matched.add(item["id"])
    return matched
