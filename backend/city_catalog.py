"""Versioned project snapshot. Only destinations and identified shops can become stops."""

from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .request_times import TimeRequestError

SOURCE = Path(__file__).with_name("catalog") / "cities.json"
CITIES = {
    "北京": "BJ",
    "上海": "SH",
    "成都": "CD",
    "杭州": "HZ",
    "大理": "DL",
    "厦门": "XM",
}
KINDS = {"place": "P", "restaurant": "F", "food_hint": "F", "route": "R"}

# Editorial search annotations, never used as evidence for opening, tickets or travel times.
ANNOTATIONS = {
    "SH": [
        ("南京路", "街区 购物 散步"),
        ("", "散步 建筑 摄影 夜景"),
        ("", "历史 园林 建筑"),
        ("上博东馆", "博物馆 室内 历史"),
        ("上博人民广场馆 人民广场馆", "博物馆 室内 历史"),
        ("", "建筑 摄影"),
        ("武康路 安福路", "街区 散步 建筑"),
        ("朱家角", "街区 历史 摄影"),
        ("", "园林 摄影"),
        ("枫泾", "历史 街区"),
        ("金山嘴", "海滨 摄影"),
        ("东方明珠", "夜景 建筑"),
    ],
    "CD": [
        ("熊猫基地 大熊猫基地", "熊猫 亲子 长距离"),
        ("成博", "博物馆 历史 室内"),
        ("武侯祠", "博物馆 历史 建筑"),
        ("锦里", "街区 摄影 夜景"),
        ("", "街区 建筑 散步"),
        ("杜甫草堂", "博物馆 历史 园林"),
        ("浣花溪", "园林 散步"),
        ("川博", "博物馆 历史 室内"),
        ("", "历史 建筑"),
        ("", "街区 散步"),
        ("春熙路", "街区 购物"),
        ("太古里", "购物 建筑 街区"),
    ],
    "HZ": [
        ("断桥残雪", "湖景 摄影"),
        ("", "湖景 散步"),
        ("孤山公园", "园林 湖景 散步"),
        ("西泠印社", "历史 建筑"),
        ("", "湖景 摄影"),
        ("西溪", "园林 散步 长距离"),
        ("", "街区 散步"),
        ("鼓楼", "历史 建筑"),
        ("灵隐 飞来峰", "历史 登高"),
        ("", "历史 建筑 摄影"),
        ("", "街区 散步"),
        ("", "园林 散步"),
    ],
    "DL": [
        ("", "历史 街区 散步"),
        ("崇圣寺 三塔", "历史 建筑"),
        ("凤阳邑", "街区 摄影"),
        ("", "街区 历史 建筑"),
        ("周城", "非遗 亲子"),
        ("古生", "湖景 摄影"),
        ("生态廊道", "散步 湖景 摄影"),
        ("磻溪 S湾 s湾", "湖景 摄影"),
        ("天龙八部", "建筑 摄影"),
        ("沙溪", "街区 历史"),
        ("巍山", "历史 街区"),
        ("床单厂", "摄影 艺术"),
    ],
    "XM": [
        ("鼓浪屿", "海滨 建筑 摄影 长距离"),
        ("", "登高 海滨 摄影"),
        ("", "园林 海滨"),
        ("钢琴博物馆", "博物馆 室内 艺术"),
        ("中山路", "街区 散步 建筑"),
        ("", "街区 摄影 海滨"),
        ("厦门大学 厦大思明校区", "建筑 摄影"),
        ("植物园", "园林 亲子 长距离"),
        ("胡里山", "历史 海滨"),
        ("白城沙滩 白城海滨", "海滨 散步"),
        ("龙舟池", "湖景 散步"),
        ("园博苑", "园林 亲子"),
    ],
}


def canonical(name):
    value = name.strip().removesuffix("市")
    return "北京" if value.lower() == "beijing" else value


def applicable(row, day):
    if not row.get("valid_from"):
        return True
    return bool(day and row["valid_from"] <= day.isoformat() <= row["valid_to"])


def validate(row, prefix):
    urls = row["sources"]
    if not (
        re.fullmatch(prefix + "-" + KINDS[row["kind"]] + r"\d{2}", row["id"])
        and row["place"]
        and row["area"]
        and row["duration_estimate"]
        and urls
        and len(urls) == len(row["titles"]) == len(row["summary_only"])
        and all(isinstance(v, bool) for v in row["summary_only"])
        and row.get("usual_closure_iso_weekday", 1) in range(1, 8)
    ):
        raise ValueError("invalid catalog row")
    for s in urls:
        url = urlsplit(s)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or re.search(r"""[\s<>"']""", s)
        ):
            raise ValueError("invalid link")
    if "valid_from" in row or "valid_to" in row:
        if date.fromisoformat(row["valid_from"]) > date.fromisoformat(row["valid_to"]):
            raise ValueError("invalid dates")


def load(city, seed):
    if city not in CITIES:
        raise TimeRequestError("当前目的地暂无推荐资料，请先添加想去的地方。")
    try:
        data = json.loads(SOURCE.read_text(encoding="utf-8"))
        stamp = date.fromisoformat(data["checked_on"]).isoformat()
        prefix = CITIES[city]
        places, food, routes = [], [], []
        seen = set()
        for row in data["places"]:
            if row["city"] != city:
                continue
            validate(row, prefix)
            if row["id"] in seen:
                raise ValueError("duplicate ID")
            seen.add(row["id"])
            if row["kind"] == "route":
                routes.append(row)
                continue
            if row["kind"] == "food_hint":
                food.append(row)
                continue
            key = row["id"][3:]
            if city == "北京":
                annotation = seed[key]
                if row["place"] != annotation["place"]:
                    raise ValueError("ID changed")
                aliases, tags = annotation["aliases"], annotation["tags"]
            else:
                a, b = ANNOTATIONS[prefix][int(key[1:]) - 1]
                aliases, tags = a.split(), b.split()
            places.append(
                dict(
                    row,
                    seed_id=row["id"],
                    id=key,
                    estimate=row["duration_estimate"],
                    tags=list(dict.fromkeys(tags + row["tags"][2:])),
                    aliases=aliases,
                )
            )
        if not places or len(set(r["place"] for r in places)) != len(places):
            raise ValueError("missing or duplicate place")
        snapshot = dict(
            city=city, checked_on=stamp, places=places, food=food, routes=routes
        )
        revision = sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()[
            :12
        ]
        return dict(snapshot, status="已启用", revision=revision)
    except (OSError, ValueError, TypeError, IndexError, KeyError) as exc:
        raise TimeRequestError(f"{city}资料暂不可用，请核对城市、编号及来源。") from exc
