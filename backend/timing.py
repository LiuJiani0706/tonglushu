"""Time checks over confirmed facts. No network, model, or database dependency."""

from datetime import date, timedelta


def minutes(value):
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def applicable(items, materials, start):
    sources = {
        s["id"]: s for s in materials if s.get("confirmed") and not s.get("deleted")
    }
    result = {}
    for item in items:
        dt = (
            (
                date.fromisoformat(start) + timedelta(days=item.get("day", 1) - 1)
            ).isoformat()
            if start
            else ""
        )
        result[item["id"]] = [
            sources[sid]
            for sid in item["source_ids"]
            if sid in sources
            and sources[sid]["place"] == item["place"]
            and (not sources[sid].get("date") or sources[sid]["date"] == dt)
        ]
    return result


def unambiguous(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def interval_findings(items, linked, route=None):
    ordered = sorted(items, key=lambda i: (i.get("day", 1), i["time"] or "99:99"))
    for idx, current in enumerate(ordered[1:], 1):
        # Also detect a long earlier visit which overlaps non-adjacent visits.
        for j, prev in enumerate(ordered[:idx]):
            day_gap = current.get("day", 1) - prev.get("day", 1)
            if day_gap > 1:
                continue
            prior = linked[prev["id"]]
            origin = {s["id"] for s in prior if s.get("date")}
            duration = unambiguous(
                s["duration_minutes"] for s in prior if s.get("duration_minutes")
            )
            transit = unambiguous(
                s["transit_minutes"]
                for s in linked[current["id"]]
                if s.get("from_source_id") in origin
                and s.get("from_place") == prev["place"]
                and s.get("date")
            )
            gap = (
                day_gap * 1440 + minutes(current["time"]) - minutes(prev["time"])
                if current["time"] and prev["time"]
                else None
            )
            label = f'{prev["place"]} {prev["time"] or "待定"} → {current["place"]} {current["time"] or "待定"}'
            issue = dict(
                item_id=current["id"],
                status="待处理",
                suggestion="缩短可选活动或挪动未预订项，保留预约后重新核对",
            )
            if gap is not None and (
                gap == 0 or duration is not None and gap < duration
            ):
                yield dict(
                    issue,
                    category="活动重叠",
                    evidence=label
                    + (f"，前项耗时 {duration} 分钟" if duration else ""),
                    impact=("两项同时开始" if not gap else f"重叠 {duration-gap} 分钟"),
                )
            elif day_gap or j != idx - 1:
                continue
            elif (
                route
                and transit is None
                and (edge := route["legs"].get(current["id"]))
                and edge["from_id"] == prev["id"]
            ):
                travel = edge.get("minutes")
                if not travel:
                    yield dict(
                        issue,
                        category="交通时间未知",
                        evidence=label,
                        impact=edge["reason"],
                        suggestion="核对本段实际交通与接驳时间",
                        status="待核实",
                    )
                    continue
                known = [
                    s["duration_minutes"] for s in prior if s.get("duration_minutes")
                ]
                stay = duration if known else edge.get("visit_min")
                detail = label + f"，站间约 {travel} 分钟"
                if stay is not None:
                    detail += f"，前项停留{'估计至少' if not known else ''} {stay} 分钟"
                if gap is not None and gap < (stay or 0) + travel:
                    yield dict(
                        issue,
                        category="交通时间不足",
                        evidence=detail,
                        impact=f"按估算至少还需 {(stay or 0)+travel-gap} 分钟，另需考虑接驳和排队",
                    )
                else:
                    yield dict(
                        issue,
                        category="站间交通待核实",
                        evidence=detail,
                        impact="地标间路网估算不含等车及接驳，仍需核对出发和到达时间",
                        status="待核实",
                    )
            elif gap is None or duration is None or transit is None:
                yield dict(
                    issue,
                    category="交通时间未知",
                    evidence=label,
                    impact="缺少时刻、停留时长或对应路线的核对记录，无法确认能否赶到",
                    suggestion="补充活动时长和两地之间的交通时间",
                    status="待核实",
                )
            elif gap < duration + transit:
                yield dict(
                    issue,
                    category="交通时间不足",
                    evidence=f"{label}，停留 {duration} 分钟，路程 {transit} 分钟",
                    impact=f"至少还需 {duration + transit - gap} 分钟",
                )


def entry_findings(item, linked, start):
    """An undated deadline is a warning, not proof of opening on a specific day."""
    from .entry_window import check_window

    facts = [s for s in linked if s.get("cutoff")]
    if not facts:
        return
    evidence = " / ".join(
        f"{s['place']} {s['cutoff']} 停止入场，来源 {s['id']} {s.get('source','')}"
        for s in facts
    )
    base = dict(item_id=item["id"], evidence=evidence, status="待核实")
    if len({s["cutoff"] for s in facts}) != 1:
        yield dict(
            base,
            category="入场依据冲突",
            impact="已确认资料的截止时间不一致",
            suggestion="核对适用场次和日期",
        )
        return
    if not start or not item["time"]:
        yield dict(
            base,
            category="入场时刻待核实",
            impact="缺少到达日期或时刻",
            suggestion="补充具体日期和时刻",
        )
        return
    day = (date.fromisoformat(start) + timedelta(days=item["day"] - 1)).isoformat()

    def stamp(clock):
        return f"{day}T{clock}+08:00"

    buffer = max(s.get("buffer_minutes", 0) for s in facts)
    check = check_window(
        stamp(item["time"]),
        [dict(id=s["id"], valid=True, cutoff=stamp(s["cutoff"])) for s in facts],
        buffer,
        day,
    )
    if check["verdict"] == "conflict":
        latest = check["latest_safe_arrival"]
        yield dict(
            base,
            status="待处理",
            category="停止入场冲突" if check["rule_code"] == "late" else "入场缓冲不足",
            impact=f"计划 {item['time']} 到达，预留 {buffer} 分钟后还差 {-check['safe_margin_minutes']} 分钟",
            suggestion=f"核对能否在 {latest[:10]} {latest[11:16]} 前到达，或更换日期。已订事项需另行核实。",
        )
    if not any(s.get("date") for s in facts):
        yield dict(
            base,
            category="入场日期待核实",
            impact="来源未标明适用日期",
            suggestion="请核对当日公告",
        )
