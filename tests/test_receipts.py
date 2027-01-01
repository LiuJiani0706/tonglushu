"""Synthetic documents only. No network, screenshots or provider credentials."""

from base64 import b64encode
from io import BytesIO

import pytest
from PIL import Image
from test_api import A, B, create, action, join, read


def tiny_picture(color="white"):
    stream = BytesIO()
    Image.new("RGB", (4, 3), color).save(stream, format="PNG")
    return "data:image/png;base64," + b64encode(stream.getvalue()).decode()


def test_invalid_image_bytes_never_reach_model_or_storage(client):
    t = create(client)
    for pic in [
        "data:image/png;base64,aGVsbG8=",
        tiny_picture().replace("png", "jpeg"),
    ]:
        action(client, t, "material", image=pic, place="馆", code=422)
        response = client.post(
            "/api/extract", headers=A, json=dict(trip_id=t["id"], image=pic)
        )
        assert response.status_code == 422
    assert not read(client, t)["materials"]


def test_reuploaded_same_reservation_keeps_only_one_live_record(client):
    t = create(client)
    join(client, t)
    fields = dict(
        confirmed=True,
        kind="预约",
        ticket_type="景点预约",
        place="测试馆",
        booked=True,
        date=t["start"],
        time="12:30",
    )
    ref = action(client, t, "material", image=tiny_picture(), **fields)
    action(client, t, "material", image=tiny_picture("gray"), code=409, **fields)
    assert read(client, t)["materials"][0]["ticket_type"] == "景点预约"
    assert "image" not in read(client, t, B)["materials"][0]
    action(client, t, "delete_material", id=ref["id"])
    action(client, t, "material", image=tiny_picture("gray"), **fields)
    assert len([m for m in read(client, t)["materials"] if not m["deleted"]]) == 1


def test_foreign_or_unknown_material_id_does_not_create_new_record(client):
    t = create(client)
    action(
        client,
        t,
        "material",
        id="not-in-this-trip",
        place="别的旅行",
        confirmed=True,
        code=404,
    )
    assert not read(client, t)["materials"]


@pytest.mark.parametrize(
    "heading,lines,category,kind,place,time,cutoff",
    [
        (
            "机票行程单",
            ["出发机场：首都机场", "起飞时间：07:25", "到达时间：10:00"],
            "机票",
            "交通",
            "首都机场",
            "07:25",
            "",
        ),
        (
            "火车票",
            ["出发站：北京南站", "开车时间：08:20"],
            "火车票",
            "交通",
            "北京南站",
            "08:20",
            "",
        ),
        (
            "酒店预订",
            ["酒店名称：示例酒店", "入住时间：14:00", "退房时间：12:00"],
            "酒店",
            "酒店",
            "示例酒店",
            "14:00",
            "",
        ),
        (
            "景点预约",
            ["场馆：示例博物馆", "入场时间：13:00", "停止入场：16:30"],
            "景点预约",
            "预约",
            "示例博物馆",
            "13:00",
            "16:30",
        ),
    ],
)
def test_local_fields_keep_dates_and_distinguish_cutoffs(
    heading, lines, category, kind, place, time, cutoff
):
    from backend.receipts import parse_lines

    data = parse_lines(
        [
            heading,
            "日期：2026年12月20日",
            *lines,
            "订单号：123456789012",
            "姓名：测试人",
        ]
    )
    assert [
        data[k] for k in ("ticket_type", "kind", "place", "time", "cutoff", "date")
    ] == [category, kind, place, time, cutoff, "2026-12-20"]
    assert "123456" not in str(data) and "测试人" not in str(data)


def test_absent_or_ambiguous_values_stay_unknown():
    from backend.receipts import parse_lines

    data = parse_lines(
        [
            "酒店预订",
            "入住时间 14:00",
            "入住时间 16:00",
            "离店日期 2026年12月25日",
            "下单时间 09:00",
            "酒店名称：示例酒店",
        ]
    )
    assert data["date"] == data["time"] == ""
    assert {"date", "time"}.issubset(data["missing"])


def test_vision_response_is_restricted_and_does_not_auto_confirm(client, monkeypatch):
    from backend import workflow

    async def external_result(*args, **kwargs):
        return dict(
            place="机场",
            kind="交通",
            ticket_type="机票",
            time="27:90",
            date="2026-02-31",
            note="旅客手机号 13800000000",
            source="订单号 123456789",
            confirmed=True,
            booked=True,
            shared=True,
            raw="secret",
        )

    monkeypatch.setenv("TLS_OCR", "model")
    monkeypatch.setattr(workflow, "infer", external_result)
    t = create(client)
    out = client.post(
        "/api/extract", headers=A, json=dict(trip_id=t["id"], image=tiny_picture())
    )
    data = out.json()
    assert out.status_code == 200 and data["place"] == "机场"
    assert data["date"] == data["time"] == "" and "raw" not in data
    assert not {"confirmed", "booked", "shared"}.intersection(data)
    assert "138" not in str(data) and "123456" not in str(data)
    assert not read(client, t)["materials"]


def test_local_recognition_missing_never_sends_to_model(client, monkeypatch):
    from backend import receipts, workflow

    monkeypatch.delenv("TLS_OCR", raising=False)
    monkeypatch.setattr(receipts.sys, "platform", "darwin")
    monkeypatch.setattr(receipts.sys, "prefix", "/missing-test-vision-path")
    called = []

    async def external(*args, **kwargs):
        called.append(True)
        raise AssertionError

    monkeypatch.setattr(workflow, "infer", external)
    t = create(client)
    out = client.post(
        "/api/extract", headers=A, json=dict(trip_id=t["id"], image=tiny_picture())
    )
    assert not called and out.status_code == 409
    assert client.get("/api/health").json()["ocr"] == "apple"


@pytest.mark.parametrize("bad", [{}, [], 123, False])
def test_malformed_image_field_cannot_enter_store(client, bad):
    action(client, create(client), "material", image=bad, place="馆", code=422)


@pytest.mark.parametrize("bad", [{}, ["trip"], 42])
def test_bad_trip_selector_does_not_reach_store(client, bad):
    response = client.post(
        "/api/extract", headers=A, json=dict(trip_id=bad, image=tiny_picture())
    )
    assert response.status_code == 422
