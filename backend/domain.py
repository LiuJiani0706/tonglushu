from copy import deepcopy
from uuid import uuid4
from datetime import date, datetime, timezone
import re
from . import decisions
from . import routing
from .timing import applicable, interval_findings, entry_findings
from .coordination import preference_findings, requirements
from .request_times import TimeRequestError, check_requested_times, scoped_clock
from fastapi import HTTPException


def uid():
    return uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat()


def require(ok, detail="输入无效", code=422):
    if not ok:
        raise HTTPException(code, detail)


def member(t, token):
    require(t is not None, "旅行不存在", 404)
    m = next((m for m in t["members"] if m["token"] == token and m["active"]), None)
    require(m, "请先通过邀请加入旅行", 403)
    return m


def organizer(t, m):
    require(t["owner"] == m["id"], "只有组织者可以操作", 403)


def planning_revision(t):
    # Old trips have only a revision. Unknown writes conservatively invalidate a run.
    return t["revision"] - t.get("non_planning_updates", 0)


def has_input(t):
    return (
        bool((t.get("published") or {}).get("items"))
        or any(
            s["confirmed"] and not s["deleted"] and s["place"].strip()
            for s in t["materials"]
        )
        or any(
            m["active"] and (m.get("preferences") or {}).get("wish", "").strip()
            for m in t["members"]
        )
    )


def audit(t, m, action):
    if action != "remind":
        t["events"].append({"at": now(), "member": m["name"], "action": action})
    t["revision"] += 1
    if action in {"task", "expense", "void_expense", "invite", "remind"}:
        t["non_planning_updates"] = t.get("non_planning_updates", 0) + 1
    if t["draft"] and action in {
        "加入旅行",
        "leave",
        "preferences",
        "request",
        "material",
        "delete_material",
    }:
        t["draft"]["stale"] = True


def public(t, m):
    t = deepcopy(t)
    # Keep historical facts and version numbers intact. Only repair the
    # presentation of older clients' contradictory text in the response copy.
    by_run = {r["id"]: r for r in t.get("runs", [])}
    for plan in [t.get("draft"), t.get("published"), *t.get("history", [])]:
        if plan:
            refresh_plan_text(plan, by_run.get(plan.get("run_id")), t)
    for x in t["members"]:
        x.pop("token", None)
    for s in t["materials"]:
        if not (s["owner"] == m["id"] or t["owner"] == m["id"] or s.get("shared")):
            s.pop("image", None)
    if t["owner"] != m["id"]:
        t.pop("invite", None)
        for run in by_run.values():
            run.pop("original_explanation", None)
    t["tasks"] = [x for x in t["tasks"] if not x["personal"] or x["creator"] == m["id"]]
    t["reminders"] = [r for r in t.get("reminders", []) if r["member_id"] == m["id"]]
    t.setdefault("interactions", [])
    for q in t["interactions"]:
        q["status"] = decisions.status(t, q)
    t["planning_revision"] = planning_revision(t)
    t["permissions"] = {"can_generate": m["id"] == t["owner"]}
    t.pop("non_planning_updates", None)
    t.pop("dedupe", None)
    t["me"] = m["id"]
    return t


def split(cents, ids):
    return {id: cents // len(ids) + (i < cents % len(ids)) for i, id in enumerate(ids)}


def balances(t):
    b = {m["id"]: {"paid": 0, "owed": 0, "net": 0} for m in t["members"]}
    for e in t["expenses"]:
        if e["void"]:
            continue
        b[e["payer"]]["paid"] += e["cents"]
        for id, c in e["shares"].items():
            b[id]["owed"] += c
    for r in b.values():
        r["net"] = r["paid"] - r["owed"]
    return b


def prefers_late(p):
    limits = re.sub(r"\s+", "", p.get("limits", ""))
    return p.get("pace") == "轻松" or bool(
        re.search(
            r"(?<!不要)(?<!不想)(?<!不能)(?<!不宜)晚(?:一?点|些|一会儿?)?(?:出门|出发|起床)"
            r"|(?:不能|不想|不要|避免|拒绝|不宜)(?:太)?早(?:起|出门|出发)",
            limits,
        )
    )


def review(items, materials, members, start="", route=None):
    out = []
    items = [i for i in items if i.get("status") != "取消"]
    evidence = applicable(items, materials, start)
    for i in items:
        linked = evidence[i["id"]]
        if i.get("status") == "已预订" and not any(s.get("booked") for s in linked):
            out.append(
                dict(
                    item_id=i["id"],
                    category="预约来源已撤销",
                    evidence="历史预约缺少有效的已确认来源",
                    impact="本次保留历史记录，不能确认预约仍有效",
                    suggestion="向原预订人核对后再决定是否继续出行",
                    status="待核实",
                )
            )
        for s in linked:
            if s.get("closed"):
                out.append(
                    dict(
                        item_id=i["id"],
                        category="闭馆冲突",
                        evidence=f"{s['date']} 闭馆，来源 {s['id']} {s['source']}",
                        impact=f"{i['place']} 当天不可参观",
                        suggestion="核对公告，改期或另选地点",
                        status="待处理",
                    )
                )
        out.extend(entry_findings(i, linked, start))
        if not any(s.get("cutoff") or s.get("closed") for s in linked):
            out.append(
                dict(
                    item_id=i["id"],
                    category="营业与预约待核实",
                    evidence="现有资料没有已确认的入场/营业条件",
                    impact=f"{i['place']} 可用时段未知",
                    suggestion="向官方或店铺核实；餐厅取号方式也需确认",
                    status="待核实",
                )
            )
    out.extend(interval_findings(items, evidence,route))
    late = [
        m["name"]
        for m in members
        if m.get("active", True) and prefers_late(m.get("preferences") or {})
    ]
    if late and any(i["time"] and i["time"] < "10:00" for i in items):
        out.append(
            dict(
                item_id="",
                category="成员偏好冲突",
                evidence="晚出门/轻松偏好：" + "、".join(late),
                impact="早间安排可能无法兼顾，未视为同意",
                suggestion="讨论分组或调整时间；保留已预订项目",
                status="待处理",
            )
        )
    return out


def recheck(plan, t, include_model=False):
    items = plan["items"]
    plan["requirements"] = requirements(t, items)
    generated = plan.get("findings", []) if include_model else []
    plan["findings"] = (
        generated
        + review(items, t["materials"], t["members"], t["start"],plan.get("routing"))
        + preference_findings(t, items)
    )
    return plan


def effective_items(t):
    """Only an explicitly confirmed booking change may amend published locks."""
    pending = t.get("pending_booking")
    for row in (t.get("published") or {}).get("items", []):
        if not pending or pending["item_id"] != row["id"]:
            yield row
        elif pending["change"] == "move":
            yield dict(row, time=pending["time"],
                       day=(date.fromisoformat(pending["date"])-date.fromisoformat(t["start"])).days+1,
                       source_ids=[pending["new_source_id"] if sid==pending["source_id"] else sid
                                   for sid in row["source_ids"]])


def protect_plan(plan, t, strict=False):
    """Validate model and manual output against business facts before storage/publish."""
    allowed = {
        s["id"] for s in t["materials"] if s["confirmed"] and not s.get("deleted")
    }
    old = list(effective_items(t))
    pending = t.get("pending_booking")
    if pending and pending["change"] == "cancel":
        require(all(i["id"] != pending["item_id"] for i in plan["items"]),
                "不能恢复已取消的预约",409)
    # Deleted sources may remain in existing items, visibly revoked in the UI.
    originals = {i["id"]: i for i in old}
    start = date.fromisoformat(t["start"]) if t["start"] else None
    booked = {
        s["id"]
        for s in t["materials"]
        if s["id"] in allowed and s.get("booked") and s.get("date") and start
    }
    covered = set()
    for i in plan["items"]:
        linked = [
            s
            for s in t["materials"]
            if s["id"] in i["source_ids"] and s["id"] in allowed
        ]
        require(
            all(s["place"] == i["place"] for s in linked),
            "来源的具体地点与行程不一致，请核对分店",
        )
        previous = originals.get(i["id"])
        historical = set(previous["source_ids"]) if previous else set()
        if strict:
            if i["lat"] is not None:
                require(
                    any(
                        s.get("lat") == i["lat"] and s.get("lng") == i["lng"]
                        for s in linked
                    )
                    or previous
                    and previous.get("lat") == i["lat"]
                    and previous.get("lng") == i["lng"],
                    "模型坐标缺少人工确认依据",
                )
        if i["status"] == "已预订":
            linked_bookings = booked.intersection(i["source_ids"])
            if previous and previous["status"] == "已预订":
                require(historical == set(i["source_ids"]), "已发布预约不能替换来源")
            else:
                require(linked_bookings, "新增预约必须有日期明确的已确认预订来源")
            for source in linked:
                if source["id"] not in linked_bookings:
                    continue
                actual_day = (date.fromisoformat(source["date"]) - start).days + 1
                require(
                    actual_day == i["day"] and source["time"] == i["time"],
                    "预约日期或时刻与确认来源不一致",
                )
            require(not (covered & linked_bookings), "同一预约不能重复安排")
            covered.update(linked_bookings)
        require(set(i["source_ids"]) <= allowed | historical, "存在无效来源引用")
        require(
            bool(t["start"]) or not i["time"], "日期未定时只能整理地点，不能生成时间表"
        )
        if t["start"]:
            require(
                i["day"]
                <= (date.fromisoformat(t["end"]) - date.fromisoformat(t["start"])).days
                + 1,
                "条目超出旅行日期",
            )
    for i in old:
        if i["status"] == "已预订":
            require(
                any(
                    all(j[k] == i[k] for k in ["id", "place", "day", "time", "status"])
                    for j in plan["items"]
                ),
                "必须保留当前已确认预约；请先核实预约变更",
                409,
            )
    require(covered == booked, "请保留所有已核对的预订及其日期、时刻和来源")
    ids = {i["id"] for i in plan["items"]}
    require(
        all(not f["item_id"] or f["item_id"] in ids for f in plan["findings"]),
        "审核关联了未知条目",
    )
    member_ids = {m["id"] for m in t["members"]}
    require(
        all(
            r["member_id"] in member_ids and set(r.get("item_ids", [])) <= ids
            for r in plan["requirements"]
        ),
        "需求归属或关联条目无效",
    )


def changes(before, after):
    old = {i["id"]: i for i in (before or {}).get("items", [])}
    new = {i["id"]: i for i in after["items"]}
    result = []
    for id, i in old.items():
        if id not in new:
            result.append("移除：" + i["place"])
        elif i != new[id]:
            labels = {
                "day": "天数",
                "time": "时间",
                "place": "地点",
                "note": "备注",
                "status": "状态",
            }
            fields = [
                f"{label}从「{i.get(k) or '未填'}」改为「{new[id].get(k) or '未填'}」"
                for k, label in labels.items()
                if i.get(k) != new[id].get(k)
            ]
            if i.get("source_ids") != new[id].get("source_ids"):
                fields.append("来源改变")
            if (i.get("lat"), i.get("lng")) != (new[id].get("lat"), new[id].get("lng")):
                fields.append("坐标改变")
            result.append("调整：" + i["place"] + "（" + "，".join(fields) + "）")
        elif i["status"] == "已预订":
            result.append("保留预约：" + i["place"])
    for id, i in new.items():
        if id not in old:
            result.append("新增：" + i["place"])
    return result or ["条目未变化；已重新审核资料与成员要求"]


MANUAL_EXPLANATION = "组织者已手动调整行程，请以本版逐站安排为准。"
MANUAL_TIME_REVIEW = "手动安排与原时间要求待核对"
_MOVE_EXPLANATION = re.compile(r"提议将(.+)调到 (\d{2}:\d{2})，保留其余安排。")


def schedule_changed(before, after):
    def fields(plan):
        return [
            (i["id"], i["place"], i["day"], i["time"], i["status"])
            for i in plan["items"]
        ]

    return fields(before) != fields(after)


def carried_periods(plan, source):
    """Keep the original period only for unchanged, still untimed stops."""
    original_rows = {(i["id"], i["place"], i["day"]) for i in source.get("items", [])}
    return {
        i["id"]: source["periods"][i["id"]]
        for i in plan["items"]
        if not i["time"]
        and i["status"] != "取消"
        and (i["id"], i["place"], i["day"]) in original_rows
        and i["id"] in source.get("periods", {})
    }


def validate_run_times(plan, run, trip):
    """Revalidate against the original request and derive untimed period labels."""
    if not run or run.get("mode") != "real" or plan.get("restored_from"):
        return
    if run.get("strategy") == "dynamic":
        return  # The bounded adjustment validates its own times against its input draft.
    request = run.get("discovery", {}).get("scope",run.get("request", ""))
    target = run.get("target_item_id")
    source = next(
        (v for v in trip.get("history", []) if v["version"] == run.get("base_version")),
        {} if run.get("base_version") == 0 else trip.get("published") or {},
    )
    previous = source.get("items", [])
    # Carry forward only still-identical stops. A client cannot supply period labels.
    periods = carried_periods(plan, source)
    if not target:
        # A later publication must not replace the original "from" time on history reads.
        windows = {}
        check_requested_times(
            plan["items"], {**trip, "published": source}, request, windows=windows
        )
        for i in plan["items"]:
            if not i["time"] and windows.get(i["id"]):
                periods[i["id"]] = windows[i["id"]]
        plan["periods"] = periods
        return
    plan["periods"] = periods
    original = next((i for i in previous if i["id"] == target), None)
    if original is None:
        raise TimeRequestError("找不到原版中的目标站点，请从当前正式版重新选择。")
    expected = scoped_clock(request, previous, original, trip)
    if expected and not any(
        i["id"] == target
        and i["time"] == expected
        and i["day"] == original["day"]
        and i["place"] == original["place"]
        and i["status"] != "取消"
        for i in plan["items"]
    ):
        raise TimeRequestError(f"这站与指定的 {expected} 不一致，请修改后再发布。")


def review_manual_times(plan, run, trip):
    """Keep deliberate manual overrides visible in the ordinary risk review."""
    try:
        validate_run_times(plan, run, trip)
    except TimeRequestError as exc:
        plan["findings"].append(
            dict(
                item_id="",
                member_ids=[],
                category=MANUAL_TIME_REVIEW,
                evidence=exc.detail,
                impact="手动调整后的行程可能与最初的要求不同。",
                suggestion="请与同行人核对本版安排，再决定是否发布。",
                status="待处理",
            )
        )


def validate_publish_times(plan, run, trip):
    """A manual override may proceed only if this discrepancy was shown for review."""
    try:
        validate_run_times(plan, run, trip)
    except TimeRequestError as exc:
        if not plan.get("manually_adjusted") or not any(
            f["category"] == MANUAL_TIME_REVIEW and f["evidence"] == exc.detail
            for f in plan["findings"]
        ):
            raise
        # The publish handler still requires explicit acceptance of all findings.


def refresh_plan_text(plan, run, trip):
    """Derive user-facing text from the same structured stops as the export."""
    reason = plan.get("explanation", "")
    move = _MOVE_EXPLANATION.fullmatch(reason)
    target = (run or {}).get("target_item_id")
    if move and not any(
        (not target or i["id"] == target)
        and i["place"] == move[1]
        and i["time"] == move[2]
        and i["status"] != "取消"
        for i in plan["items"]
    ):
        plan["explanation"] = MANUAL_EXPLANATION
    elif run and run.get("mode") == "real" and reason != MANUAL_EXPLANATION:
        try:
            validate_run_times(plan, run, trip)
        except TimeRequestError as exc:
            plan["explanation"] = "此版有时间要求未核实。" + exc.detail
    if run and plan.get("explanation") != reason:
        run.setdefault("original_explanation", reason)
    if run or move or plan.get("explanation") != reason or reason == MANUAL_EXPLANATION:
        plan["markdown"] = plan_markdown(plan)


def plan_markdown(plan):
    # Store a readable Markdown mirror, but keep structured fields authoritative.
    import re

    def plain(value):
        return re.sub(r"[<>\[\]#*_`]", "", str(value)).replace("\n", " ")

    lines = ["# 旅行路书", "", plain(plan["explanation"]), ""]
    if plan.get("booking_change"):
        lines.extend(["预约变更 · " + plain(plan["booking_change"]["summary"]), ""])
    route=plan.get("routing") or {}
    if route.get("legs"):
        lines.extend(["站间路线 · "+routing.MODES[route["mode"]]+" · 公共地标附近路网估算，不含实时拥堵、等车、停车及步行接驳。",
            routing.SOURCE+"（ODbL） "+routing.CREDIT+" · 纠正地图 "+routing.FIX,""])
    for day in sorted({i["day"] for i in plan["items"]}):
        lines.extend([f"## 第 {day} 天", ""])
        if info:=route.get("days",{}).get(str(day)):
            lines.extend([routing.summary(info)+" · "+info["reason"]+" · "+(info["date"] or "日期待定"),""])
        for i in sorted(
            (i for i in plan["items"] if i["day"] == day),
            key=lambda i: i["time"] or "99:99",
        ):
            period = plan.get("periods", {}).get(i["id"]) if not i["time"] else ""
            idea = plan.get("ideas",{}).get(i["id"])
            lines.extend(
                [
                    f"- {i['time'] or '时间待定'} {plain(i['place'])}（{i['status']}）"
                    + (f" · {plain(period)}" if period else ""),
                    f"  {plain(i['note'])}",
                ]
            )
            if edge:=route.get("legs",{}).get(i["id"]):
                lines.append("  从上一站出发 · "+routing.label(edge))
                for issue in plan.get("findings",[]):
                    if issue["item_id"]==i["id"] and issue["category"] in ("交通时间不足","活动重叠") and issue["status"]!="已解决":
                        lines.append("  时间提醒 · "+issue["category"]+"，"+plain(issue["impact"]))
                if edge.get("at"):
                    lines.append(f"  参考点 {plain(edge['start_label'])} → {plain(edge['end_label'])} · 查询于 {edge['at']} · 路网端点距地标约 {edge['start_gap']} / {edge['end_gap']} 米")
            if idea:
                slot = f"建议{idea['slot']} · " if idea.get("slot") else ""
                estimate = f"估计停留 {plain(idea['estimate'])} · " if idea["estimate"] else ""
                label=plain(idea.get("city","北京"))+"资料库"
                if idea.get("seed_id"):
                    label += f" · {idea['seed_id']} · {idea['checked_on']}"
                lines.append(f"  {label} · {plain(idea['area'])} · {plain(idea['reason'])} · {slot}{estimate}资料{idea['status']}，开放、预约及路程待核实")
                if idea.get("fact"):
                    lines.append("  资料记载 " + plain(idea["fact"]))
                if idea.get("advice"):
                    lines.append("  游览建议 " + plain(idea["advice"]))
                if idea.get("check"):
                    lines.append("  出发前核对 " + plain(idea["check"]))
                for url, summary in zip(idea["sources"], idea["summary_only"]):
                    lines.append(("  来源（仅摘要） " if summary else "  来源 ") + url)
                if tip:=idea.get("food_tip"):
                    lines.append(f"  美食灵感 · {tip['id']} · {plain(tip['place'])}（门店待选，不占行程）")
                    lines.append("  请核对 " + plain(tip["check"]))
                    for url,summary in zip(tip["sources"],tip["summary_only"]):
                        lines.append(("  美食来源（仅摘要） " if summary else "  美食来源 ")+url)
        lines.append("")
    return "\n".join(lines)
