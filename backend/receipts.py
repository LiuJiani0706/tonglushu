"""Decode only supported screenshots and return unconfirmed, allowlisted hints."""

import asyncio
import base64
import io
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

from fastapi import HTTPException
from PIL import Image

from .domain import require

KINDS = {"机票": "交通", "火车票": "交通", "酒店": "酒店", "景点预约": "预约"}
PII = re.compile(
    r"(?:订单|证件|手机号|身份证|护照|姓名|旅客|乘客|联系人|电话|凭证号|取票码|验证码|确认号|@|\d{7,})"
)
TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
DATE = re.compile(r"(?<!\d)(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?(?!\d)")


def ocr_engine():
    return os.getenv("TLS_OCR", "apple" if sys.platform == "darwin" else "model")


def decode_image(image):
    require(isinstance(image, str) and len(image) < 7_000_000, "图片格式或大小无效")
    header, _, encoded = image.partition(",")
    kind = {
        "data:image/png;base64": "PNG",
        "data:image/jpeg;base64": "JPEG",
        "data:image/webp;base64": "WEBP",
    }.get(header)
    require(kind, "仅支持 PNG、JPEG 或 WebP")
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw), formats=[kind]) as pic:
            require(
                pic.width * pic.height <= 24_000_000
                and not getattr(pic, "is_animated", False),
                "请使用不超过 2400 万像素的静态截图",
            )
            pic.load()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422, "图片内容损坏或格式不匹配") from None
    return raw


def clean_date(value):
    match = DATE.fullmatch(value)
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return ""


def clean_time(value):
    match = TIME.fullmatch(value)
    return f"{int(match[1]):02}:{match[2]}" if match else ""


def candidates(raw, source):
    require(isinstance(raw, dict), "未能读取截图，请手动填写", 502)

    def value(key):
        v = raw.get(key)
        return v.strip() if isinstance(v, str) else ""

    category = value("ticket_type")
    place = value("place")
    if len(place) > 150 or PII.search(place) or "\n" in place:
        place = ""
    kind = KINDS.get(category, value("kind"))
    result = dict(
        ticket_type=category if category in KINDS else "",
        kind=kind if kind in KINDS.values() else "用户补充",
        place=place,
        date=clean_date(value("date")),
        time=clean_time(value("time")),
        cutoff=clean_time(value("cutoff")),
        source=source,
        note="",
    )
    result["missing"] = [
        k for k in ("place", "date", "time", "ticket_type") if not result[k]
    ]
    return result


def parse_lines(lines):
    # A second conflicting candidate makes the field unknown. Never infer a year.
    data = {name: set() for name in ("place", "date", "time", "cutoff", "ticket_type")}
    categories = {
        "机票": r"航班|起飞|机票",
        "火车票": r"高铁|火车票|铁路|开车时间",
        "酒店": r"酒店|入住",
        "景点预约": r"景点预约|场馆|入场|入园|参观预约",
    }
    for raw in lines:
        line = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw))
        if PII.search(line):
            continue
        for category, pattern in categories.items():
            if re.search(pattern, line):
                data["ticket_type"].add(category)
        label = re.match(
            r"^(?:出发机场|起飞机场|出发站|始发站|车站|酒店名称|酒店名|场馆|景点名称|预约地点|地点|目的地):?(.+)$",
            line,
        )
        if label:
            data["place"].add(label[1])
        if re.match(
            r"^(?:下单|离店|退房|到达|到站|支付|结束|取消|预订时间|出票)", line
        ):
            continue
        if re.match(
            r"^(?:日期|\d{4}|乘车|入住|航班|出发|起飞|参观|游览|入场|预约|使用|入园)",
            line,
        ):
            data["date"].update(clean_date(m[0]) for m in DATE.finditer(line))
        times = [clean_time(m[0]) for m in TIME.finditer(line)]
        if re.match(r"^(?:停止入场|停止入园|最晚入场|最后入场)", line):
            data["cutoff"].update(times)
        elif re.match(
            r"^(?:入住|出发|开车|起飞|入场|入园|乘车|参观|预约时段|游览)", line
        ):
            data["time"].update(times)
    return candidates(
        {k: next(iter(v)) for k, v in data.items() if len(v) == 1}, "本机识别，待核对"
    )


async def apple_extract(raw):
    binary = Path(sys.prefix) / "bin" / "tls-vision"
    require(
        sys.platform == "darwin" and binary.is_file(),
        "未安装本机识别组件，请手填或配置识别服务",
        409,
    )
    proc = await asyncio.create_subprocess_exec(
        str(binary),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await proc.communicate(raw)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    require(proc.returncode == 0, "本机识别失败，请手动填写", 502)
    return parse_observations(json.loads(output))


def parse_observations(observations):
    from .receipt_layout import parse_observations as parse

    return parse(observations)
