"""Offline OCR integration using generated, labelled text images, not real orders."""

import base64, io, os, sys, tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
cases = [
    ("机票", "机票行程单", "出发机场", "首都机场", "起飞时间", "到达时间 18:55"),
    ("火车票", "火车票", "出发站", "北京南站", "开车时间", "到站时间 19:00"),
    ("酒店", "酒店预订", "酒店名称", "示例酒店", "入住时间", "退房时间 12:00"),
    ("景点预约", "景点预约", "场馆", "示例博物馆", "入场时间", "停止入场 16:30"),
]


def run():
    from backend.app import app
    from fastapi.testclient import TestClient

    errors = 0
    with TestClient(app) as c:
        c.headers.update({"X-Identity": "synthetic-ocr-only"})
        t = c.post(
            "/api/trips", json={"name": "测试", "person": "甲", "destination": "北京"}
        ).json()
        for category, title, label, name, when, extra in cases:
            for n in range(5):
                font = ImageFont.truetype(
                    "/System/Library/Fonts/STHeiti Medium.ttc", 30 + n * 3
                )
                pic = Image.new("RGB", (850, 630), "#f3f5fa" if n % 2 else "white")
                lines = [
                    title,
                    f"{label}：{name}",
                    f"{when}：{10+n}:20",
                    extra,
                    "订单号 123456789012",
                ]
                if n != 4:
                    lines.insert(
                        2,
                        (
                            f"日期：2026年12月{20+n}日"
                            if n % 2
                            else f"日期 2026-12-{20+n}"
                        ),
                    )
                pen = ImageDraw.Draw(pic)
                for i, line in enumerate(lines):
                    pen.text((50, 40 + i * 90), line, font=font, fill="#18304C")
                buf = io.BytesIO()
                fmt = ["png", "jpeg", "webp"][n % 3]
                pic.save(buf, format=fmt)
                image = (
                    f"data:image/{fmt};base64,"
                    + base64.b64encode(buf.getvalue()).decode()
                )
                r = c.post("/api/extract", json={"trip_id": t["id"], "image": image})
                expected = dict(
                    ticket_type=category,
                    place=name,
                    time=f"{10+n}:20",
                    date=f"2026-12-{20+n}" if n != 4 else "",
                    cutoff="16:30" if category == "景点预约" else "",
                )
                data = r.json()
                wrong = [k for k, v in expected.items() if data.get(k) != v]
                print(category, n, r.status_code, wrong, flush=True)
                if n == 0 and r.status_code != 200:
                    raise RuntimeError(r.status_code)
                assert "123456" not in str(data) and "booked" not in data
                errors += len(wrong)
        assert not c.get("/api/trips/" + t["id"]).json()["materials"]
    print(
        "20 synthetic images; mismatched fields:",
        errors,
        "of 100 (unknown fields included)",
    )
    assert not errors


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            TLS_DB=tmp + "/ocr.sqlite",
            TLS_STORE="sqlite",
            TLS_OCR="apple",
            TLS_API_ONLY="1",
            MODEL_API_KEY="",
            MODEL_BASE_URL="",
            MODEL_NAME="",
            PYTHON_DOTENV_DISABLED="1",
        )
        run()
