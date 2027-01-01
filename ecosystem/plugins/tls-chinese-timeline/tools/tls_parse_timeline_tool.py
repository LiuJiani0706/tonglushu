"""同路书 · 中文时间与目标解析。独立只读工具。"""

from copy import deepcopy
import json
from jsonschema import Draft202012Validator
from openjiuwen.core.foundation.tool import Tool, ToolCard


def ensure(condition: bool, message: str) -> None:
    """Reject inconsistent inputs before applying scheduling rules."""
    if not condition:
        raise ValueError(message)


def unique(values: list, label: str) -> None:
    """Check identity fields before building a dictionary."""
    ensure(len(values) == len(set(values)), label + "不能重复")


from datetime import date, timedelta
import re
from unicodedata import normalize


class TimeRequestError(ValueError):
    """Only application-authored guidance may cross the workflow boundary."""

    def __init__(self, detail):
        self.detail = detail
        super().__init__(detail)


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


def _check_ordinals(markers, items, item, day):
    """Resolve positions in the original day's visible timeline, never model row indices."""
    if day is None and len({i["day"] for i in items}) > 1:
        raise TimeRequestError(
            "行程有多天，请写明第几天的第几站，或只写所选地点的改动。"
        )
    # Match the web timeline and export, including non-editable bookings.
    # Stable ties are fine for display but cannot identify a stop unambiguously.
    ordered = sorted(
        (i for i in items if i["day"] == item["day"]),
        key=lambda i: i["time"] or "99:99",
    )
    for marker in markers:
        n = _day_number(marker[1]) if marker[1] else len(ordered)
        if not 1 <= n <= len(ordered):
            raise TimeRequestError("这一天没有这个序号的站点，请核对正式版行程。")
        stop = ordered[n - 1]
        if sum(i["time"] == stop["time"] for i in ordered) > 1:
            raise TimeRequestError(
                "这一天有多站时间相同或待定，请去掉序号，直接写所选地点的改动。"
            )
        if stop["id"] != item["id"]:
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


def run(data: dict) -> dict:
    """Bind Chinese time references to a supplied, immutable timeline."""
    start = date.fromisoformat(data["start"])
    length = (date.fromisoformat(data["end"]) - start).days + 1
    ensure(1 <= length <= 366, "日程跨度应在 1 至 366 天之间")
    items = data["items"]
    unique([i["id"] for i in items], "事项编号")
    for item in items:
        ensure(type(item["day"]) is int and item["day"] <= length, "事项日期超出范围")
        item.update(status="已预订" if item.get("locked") else "计划", source_ids=[])
        item.setdefault("time", "")
    text = normalized(data["text"])
    selected = data.get("selected")
    if selected:
        ensure(any(item["id"] == selected for item in items), "没有相应的选中项")
    if re.search(
        r"不要|不用|不再|不能|不想|不必|不可|不改|不安排|不取消|别|暂缓|是否|要不要|如果|可以吗|行吗|不去|[?？]|可能|不提前|不推迟|不延后|不延迟|不往|不调|不挪|不移|不晚|保留|不动",
        text,
    ):
        return {"status": "clarify", "message": "请确认原意及明确要调整的事项。"}
    if _RELATIVE_DAY.search(text):
        return {"status": "clarify", "message": "请指明日程第几天或具体日期。"}
    try:
        if selected:
            row = next((x for x in items if x["id"] == selected), None)
            ensure(row is not None, "没有相应的选中项")
            if row.get("locked"):
                return {"status": "locked", "id": selected}
            if len(
                re.findall(r"提前|推迟|延迟|延后|往后|往前|取消", text)
            ) > 1 or re.search(r"顺延|重排|一起改|所有站|全部|其余|后面也|剩下的", text):
                raise TimeRequestError("请直接说明目标动作。")
            text = re.sub(
                r"(提前|推迟|延迟|延后|往后推|往前推|往后|往前)\s*半(?:个)?小时",
                lambda m: m.group(1).removesuffix("推") + "30分钟",
                text,
            )
            clock = scoped_clock(text, items, row, data)
            if clock and re.search(r"分钟|刻钟|小时|取消", text):
                raise TimeRequestError("一次仅核对一个目标时间。")
            action = "set_time"
            if not clock:
                moves = re.findall(
                    r"(提前|推迟|延迟|延后|往后|往前)\s*([0-9]{1,4})\s*分钟", text
                )
                if (
                    len(moves) == 1
                    and row["time"]
                    and "取消" not in text
                    and len(re.findall(r"分钟|小时|刻钟", text)) == 1
                ):
                    verb, amount = moves[0]
                    hour, minute = map(int, row["time"].split(":"))
                    new = (
                        60 * hour
                        + minute
                        + int(amount) * (-1 if verb in ("提前", "往前") else 1)
                    )
                    if not (0 <= new < 1440 and int(amount) > 0):
                        raise TimeRequestError("不能跨日调整或移动零分钟。")
                    clock = f"{new//60:02}:{new%60:02}"
                elif text.count("取消") == 1 and not re.search(
                    "保留|不动|提前|调整|推迟|分钟|小时|改为|改到", text
                ):
                    action = "remove"
                else:
                    raise TimeRequestError(
                        "请写明目标时刻、提前或推迟的分钟数，或明确取消。"
                    )
            return dict(
                status="proposal",
                action=action,
                id=selected,
                day=row["day"],
                time=clock,
            )
        windows = {}
        exact = check_requested_times(items, data, text, fill=True, windows=windows)
        results = {
            i["id"]: dict(
                day=i["day"],
                date=(start + timedelta(days=i["day"] - 1)).isoformat(),
                period=windows.get(i["id"], ""),
                time=i["time"] or None,
            )
            for i in items
            if i["id"] in windows or i["id"] in exact
        }
        if not results:
            raise TimeRequestError("未找到可唯一对应的时间与事项，请写明完整名称。")
        return {"status": "parsed", "assignments": results}
    except TimeRequestError as err:
        return {"status": "clarify", "message": err.detail}


class TlsParseTimelineTool(Tool):
    """把明确的中文日期、时段、钟点绑定到具名事项。调整时按原时间线校验所选站点，遇到歧义请用户澄清。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="tls_parse_timeline",
                name="tls_parse_timeline",
                description="把明确的中文日期、时段、钟点绑定到具名事项。调整时按原时间线校验所选站点，遇到歧义请用户澄清。",
                input_params={
                    "type": "object",
                    "description": "解析中文指令",
                    "properties": {
                        "start": {
                            "type": "string",
                            "description": "首日",
                            "minLength": 1,
                            "maxLength": 10,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                        },
                        "end": {
                            "type": "string",
                            "description": "末日",
                            "minLength": 1,
                            "maxLength": 10,
                            "pattern": "^\\d{4}-\\d\\d-\\d\\d$",
                        },
                        "text": {
                            "type": "string",
                            "description": "中文原话",
                            "minLength": 1,
                            "maxLength": 350,
                            "pattern": "\\S",
                        },
                        "items": {
                            "type": "array",
                            "description": "已有事项，候选事项可省略时间",
                            "minItems": 1,
                            "maxItems": 32,
                            "items": {
                                "type": "object",
                                "description": "原始时间线中的一项",
                                "properties": {
                                    "id": {
                                        "type": "string",
                                        "description": "事项编号",
                                        "minLength": 1,
                                        "maxLength": 48,
                                        "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                                    },
                                    "place": {
                                        "type": "string",
                                        "description": "地点或任务全称",
                                        "minLength": 1,
                                        "maxLength": 80,
                                        "pattern": "\\S",
                                    },
                                    "day": {
                                        "type": "integer",
                                        "description": "日程第几天",
                                        "minimum": 1,
                                        "maximum": 366,
                                    },
                                    "time": {
                                        "type": "string",
                                        "description": "现有时间，可省略",
                                        "minLength": 1,
                                        "maxLength": 5,
                                        "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                                    },
                                    "locked": {
                                        "type": "boolean",
                                        "description": "已确认或不可修改",
                                    },
                                },
                                "required": ["id", "place", "day"],
                                "additionalProperties": False,
                            },
                        },
                        "selected": {
                            "type": "string",
                            "description": "只在单项调整时传入目标编号",
                            "minLength": 1,
                            "maxLength": 48,
                            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$",
                        },
                    },
                    "required": ["start", "end", "text", "items"],
                    "additionalProperties": False,
                },
            )
        )
        self._validator = Draft202012Validator(self.card.input_params)

    async def invoke(self, inputs: dict, **kwargs) -> dict:
        """Run with an isolated copy. Read success before inspecting result."""
        try:
            if len(json.dumps(inputs, ensure_ascii=False, allow_nan=False)) > 80000:
                raise ValueError("输入过长")
            problem = next(self._validator.iter_errors(inputs), None)
            if problem is not None:
                return {
                    "success": False,
                    "error": "字段不合约",
                    "field": problem.json_path,
                    "rule": problem.validator,
                }
            result = run(deepcopy(inputs))
            return {"success": True, "result": result}
        except (
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            ArithmeticError,
            RecursionError,
        ) as error:
            return {
                "success": False,
                "error": (
                    str(error)[:200]
                    if isinstance(error, ValueError)
                    else "输入值不符合业务约束"
                ),
            }
        except Exception:
            return {"success": False, "error": "工具执行失败，结果不可用"}

    async def stream(self, inputs: dict, **kwargs):
        """Yield one complete result without incremental decisions."""
        yield await self.invoke(inputs, **kwargs)
