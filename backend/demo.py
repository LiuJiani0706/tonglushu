"""Clearly labelled synthetic Beijing sample, never presented as current venue facts."""

from .domain import uid


def seed(t):
    people = [
        ("小周（示例）", "轻松", "什刹海", "第二天晚出门"),
        ("阿宁（示例）", "适中", "", "不吃辣"),
    ]
    for name, pace, wish, limits in people:
        t["members"].append(
            dict(
                id=uid(),
                name=name,
                token=uid(),
                active=True,
                preferences=dict(
                    pace=pace,
                    budget="1500",
                    budget_scope="每人总额",
                    currency="CNY",
                    diet="不确定",
                    wish=wish,
                    limits=limits,
                ),
            )
        )
    t["members"][0]["preferences"] = dict(
        pace="适中",
        budget="1500",
        budget_scope="每人总额",
        currency="CNY",
        diet="清淡",
        wish="",
        limits="保留已确认预约",
    )
    records = [
        (
            "故宫博物院",
            "2026-12-05",
            "09:00",
            "16:00",
            "预约",
            "已确认的上午预约；时间仅为演示假设。",
            True,
            39.9163,
            116.3972,
        ),
        (
            "景山公园",
            "2026-12-05",
            "16:30",
            "16:00",
            "官方信息",
            "此处故意设置停止入场冲突，用于审核演示。并非实际开放时间。",
            False,
            39.9250,
            116.3967,
        ),
        (
            "四季民福（故宫店）",
            "2026-12-05",
            "18:00",
            "",
            "网友经验",
            "收藏中的取号提醒：到店前核实。适用门店仅为故宫店，日期未知。",
            False,
            None,
            None,
        ),
        (
            "北海公园",
            "2026-12-06",
            "08:30",
            "",
            "用户补充",
            "想去湖边走走；可与晚出门偏好一起商量。",
            False,
            39.9255,
            116.3895,
        ),
    ]
    for place, date, time, cutoff, kind, note, booked, lat, lng in records:
        t["materials"].append(
            dict(
                id=uid(),
                owner=t["owner"],
                place=place,
                date=date,
                time=time,
                cutoff=cutoff,
                kind=kind,
                source="内置演示假设（非实时官方信息）",
                note=note,
                booked=booked,
                shared=False,
                image=None,
                confirmed=True,
                deleted=False,
                lat=lat,
                lng=lng,
            )
        )
    for title, personal in [
        ("公共插排", False),
        ("确认景山入场规则", False),
        ("身份证", True),
    ]:
        t["tasks"].append(
            dict(
                id=uid(),
                title=title,
                personal=personal,
                creator=t["owner"],
                assignee=None,
                state="未认领",
            )
        )
    t["requests"].append(
        dict(
            id=uid(),
            member_id=t["members"][1]["id"],
            name=t["members"][1]["name"],
            text="第二天想晚一点出门，已约好的故宫保留。",
            status="待处理",
            at="2026-11-11T00:00:00+08:00",
        )
    )
    t["demo"] = True
    return t
