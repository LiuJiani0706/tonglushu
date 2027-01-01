"""Derive member-owned requests and comparable constraints from confirmed trip state."""

import json
import sys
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
            if "素食" in interests(p.get("diet", "")) and any(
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


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, need, allowed):
    require(
        type(obj) is dict and set(need) <= obj.keys() <= set(allowed),
        "字段缺失或含未定义的字段",
    )


def unique_rows(rows, lo, hi):
    require(type(rows) is list and lo <= len(rows) <= hi, "成员或事项数量超限")
    ids = set()
    for r in rows:
        k = r.get("id") if type(r) is dict else None
        require(
            isinstance(k, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", k)
            and k not in ids,
            "需要互不重复的简短英文或数字代号",
        )
        ids.add(k)


def verify_clock(t):
    require(
        isinstance(t, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t),
        "时刻应使用 24 小时制 HH:MM",
    )


def assess(data):
    """Check only explicit preferences and agreed dates, without issuing replies."""
    fields(
        data, ["start", "end", "members", "items"], ["start", "end", "members", "items"]
    )
    for k in ("start", "end"):
        require(
            isinstance(data[k], str)
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", data[k]),
            "日期格式应为 YYYY-MM-DD",
        )
    days = (
        date.fromisoformat(data["end"]) - date.fromisoformat(data["start"])
    ).days + 1
    require(1 <= days <= 366, "日期跨度应为 1 至 366 天")
    unique_rows(data["members"], 2, 16)
    unique_rows(data["items"], 0, 80)
    members = []
    unclear = []
    for m in data["members"]:
        fields(m, ["id", "preferences"], ["id", "preferences"])
        p = m["preferences"]
        fields(p, [], set(PREF_FIELDS) | {"budget", "budget_scope"})
        for k, v in p.items():
            if k == "earliest_start":
                verify_clock(v)
            elif k == "max_stops":
                require(
                    type(v) is int and 1 <= v <= 80, "每天最多站数应为 1 至 80 的整数"
                )
            elif k == "budget":
                require(
                    isinstance(v, str)
                    and re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.[0-9]{1,2})?", v),
                    "预算应为非负金额字符串，最多两位小数",
                )
            elif k == "budget_scope":
                require(
                    v in ("个人日均", "全队日均", "个人总额", "全队总额", "不确定"),
                    "预算口径不明确",
                )
            else:
                require(
                    isinstance(v, str) and 0 < len(v) <= 120 and v == v.strip(),
                    "偏好必须是简明文本",
                )
        require(("budget" in p) == ("budget_scope" in p), "预算与口径应同时给出")
        if p.get("budget_scope") == "不确定":
            unclear.append(dict(member=m["id"], field="budget_scope"))
        members.append(dict(id=m["id"], name=m["id"], active=True, preferences=p))
    items = []
    for i in data["items"]:
        fields(i, ["id", "place", "day"], ["id", "place", "day", "time", "cancelled"])
        require(
            isinstance(i["place"], str)
            and i["place"].strip()
            and len(i["place"]) <= 100,
            "请提供地点或活动名",
        )
        require(type(i["day"]) is int and 1 <= i["day"] <= days, "事项日期超出给定行程")
        require(type(i.get("cancelled", False)) is bool, "取消状态需为布尔值")
        if "time" in i:
            verify_clock(i["time"])
        elif not i.get("cancelled"):
            unclear.append(dict(item=i["id"], field="time"))
        items.append(
            dict(
                i,
                status="取消" if i.get("cancelled") else "计划",
                time=i.get("time", ""),
            )
        )
    trip = dict(start=data["start"], end=data["end"], members=members, requests=[])
    issues = preference_findings(trip, items)
    needs = requirements(trip, items)
    targets = sorted(
        {
            mid
            for issue in issues
            if issue["category"] in {"体力限制冲突", "最早出发冲突"}
            for mid in issue["member_ids"]
        }
    )
    return dict(
        requirements=needs,
        findings=issues,
        missing=unclear,
        ask_individually=targets,
        published=False,
    )


def read_unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "同名字段重复")
        result[k] = v
    return result


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(80001)
        require(len(raw) <= 80000, "输入请缩减至 80000 字节以内")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=read_unique)
        out = assess(data)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, OverflowError, RecursionError) as err:
        msg = str(err) if type(err) is ValueError else "请检查输入是否为有效 UTF-8 JSON"
        print(json.dumps({"error": msg[:140]}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
