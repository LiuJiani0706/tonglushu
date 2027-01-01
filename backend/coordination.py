"""Derive member-owned requests and comparable constraints from confirmed trip state."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

PREF_FIELDS = {
    "pace": "节奏",
    "wish": "想去",
    "interests": "兴趣",
    "avoid": "不感兴趣",
    "limits": "硬限制",
    "diet": "饮食",
    "earliest_start": "最早出发",
    "max_stops": "每天最多站数",
}


def participants(t):
    return [m for m in t["members"] if m["active"]]


def requirements(t, items):
    """AI suggestions cannot replace a person's words or an organizer's response."""
    result = []
    members = participants(t)
    for m in members:
        p = m["preferences"] or {}
        for key, label in PREF_FIELDS.items():
            value = str(p.get(key, "")).strip()
            if not value or value == "不确定":
                continue
            links = [
                i["id"]
                for i in items
                if key == "wish" and i["place"] == value and i["status"] != "取消"
            ]
            hard = key in {"limits", "max_stops", "earliest_start"}
            result.append(
                dict(
                    member_id=m["id"],
                    text=value,
                    kind=label,
                    priority="hard" if hard else "soft",
                    status="待讨论",
                    reason=(
                        "已关联候选地点，待本人确认"
                        if links
                        else f"{label}已记录，需核对安排"
                    ),
                    item_ids=links,
                )
            )
        if p.get("budget", "") != "":
            result.append(
                dict(
                    member_id=m["id"],
                    text=f'{p["budget"]} 元 · {p["budget_scope"]}',
                    kind="预算",
                    priority="soft",
                    status="待讨论",
                    reason="未核实实际花费，不能确认满足预算",
                    item_ids=[],
                )
            )
    active = {m["id"] for m in members}
    for q in t["requests"]:
        if q["member_id"] in active:
            result.append(
                dict(
                    member_id=q["member_id"],
                    request_id=q["id"],
                    kind="建议",
                    priority="unclassified",
                    text=q["text"],
                    status=q["status"],
                    reason=q.get("explanation", "等待组织者逐条回应"),
                    item_ids=[],
                )
            )
    return result


def interests(text):
    return {s.strip() for s in re.split("[、，,；;]", text) if s.strip()}


def preference_findings(t, items):
    people = participants(t)
    budgets = []
    issues = []
    by_day = defaultdict(list)
    for item in items:
        if item["status"] != "取消":
            by_day[item["day"]].append(item)

    def report(category, who, reason, effect, option, item_id=""):
        issues.append(
            dict(
                category=category,
                member_ids=[m["id"] for m in who],
                evidence="、".join(m["name"] for m in who) + "：" + reason,
                impact=effect,
                suggestion=option,
                item_id=item_id,
                status="待处理",
            )
        )

    for m in people:
        p = m["preferences"] or {}
        earliest = p.get("earliest_start")
        cap = p.get("max_stops")
        for day, entries in by_day.items():
            if cap and len(entries) > cap:
                report(
                    "体力限制冲突",
                    [m],
                    f"每天最多 {cap} 站",
                    f"第 {day} 天有 {len(entries)} 站",
                    "保留已订事项，减少可选地点或分组休息",
                )
            for item in entries:
                if earliest and item["time"] and item["time"] < earliest:
                    report(
                        "最早出发冲突",
                        [m],
                        f"最早 {earliest} 出发",
                        f'{item["place"]} 安排在 {item["time"]}',
                        "预约不动，讨论晚些会合或改动非预约项目",
                        item["id"],
                    )
        scope = p.get("budget_scope", "不确定")
        if p.get("budget", "") != "" and scope != "不确定":
            amount = Decimal(str(p["budget"]))
            if "日均" in scope:
                if not t["start"]:
                    continue
                amount *= (
                    date.fromisoformat(t["end"]) - date.fromisoformat(t["start"])
                ).days + 1
            if "全队" in scope:
                amount /= len(people)
            budgets.append((amount, m))
        for peer in people:
            if m == peer:
                continue
            other = peer["preferences"] or {}
            overlap = interests(p.get("interests", "")) & interests(
                other.get("avoid", "")
            )
            if overlap:
                report(
                    "兴趣冲突",
                    [m, peer],
                    "、".join(sorted(overlap)),
                    "一位希望参与，另一位希望避开",
                    "分成两组，并确定会合地点和时间",
                )
            if "素食" in p.get("diet", "") and any(
                k in interests(other.get("diet", "")) for k in ("烤肉", "烤鸭", "牛排")
            ):
                report(
                    "饮食分歧",
                    [m, peer],
                    "素食与肉类偏好并存",
                    "同一菜单未必兼顾",
                    "先确认是否有合适的素食选项，必要时分桌",
                )
    if len(budgets) > 1:
        low, a = min(budgets, key=lambda pair: pair[0])
        high, b = max(budgets, key=lambda pair: pair[0])
        if high - low >= Decimal("0.01"):
            report(
                "预算分歧",
                [a, b],
                f"按当前人数和天数折算，每人总额分别为 {low:.2f} 和 {high:.2f} 元",
                "尚未核实花费，个人预算存在差异",
                "先按较低额度核对公共项目，额外消费分开决定",
            )
    return issues
