"""Contract checks use synthetic markup and transport errors. Live checks run separately."""

import pytest
import httpx
from test_api import A, B, create, action, read


def test_season_cutoff_not_exhibition_or_holiday_claim():
    from backend.references import venue

    html = "除法定节假日外，全年周一全天闭馆。"
    for season, prefix, close in [
        ("淡", "每年11月1日至来年3月31日", "14:05"),
        ("旺", "每年4月1日至10月31日", "17:10"),
    ]:
        html += (
            prefix
            + "采用"
            + season
            + "季开放时间开放入馆时间：8:10停止入馆时间："
            + close
            + "临时展厅停止入馆时间：16:55闭馆时间：18:00"
        )
    for day, cutoff in [
        ("2026-03-31", "14:05"),
        ("2026-04-01", "17:10"),
        ("2026-10-31", "17:10"),
        ("2026-11-01", "14:05"),
    ]:
        data = venue(html, "须实名预约参观", day)
        assert (
            data["opens"] == "08:10"
            and data["cutoff"] == cutoff
            and data["closes"] == "18:00"
        )
        assert data["reservation_required"] and "closed" not in data
    assert venue(html, "须实名预约参观", "2026-12-21")["check_monday"]
    assert not venue(html, "须实名预约参观", "2026-12-22")["check_monday"]


def test_markup_drift_or_bad_route_never_invents_facts():
    from backend.references import venue, walk

    with pytest.raises(ValueError):
        venue("网站维护中", "须实名预约参观", "2026-12-01")
    for result in [
        {},
        {"code": "NoRoute"},
        {"code": "Ok", "routes": [{"duration": -10}]},
        {"code": "Ok", "routes": [{"duration": "30"}]},
    ]:
        with pytest.raises(ValueError):
            walk(result)
    assert walk({"code": "Ok", "routes": [{"duration": 60.1}]})["transit_minutes"] == 2


def test_reference_requires_membership_and_never_uses_an_arbitrary_place(
    client, monkeypatch
):
    t = create(client)
    sid = action(
        client, t, "material", place="私人地点", date=t["start"], confirmed=True
    )["id"]

    def request(h):
        return client.post(
            "/api/reference",
            headers=h,
            json=dict(
                trip_id=t["id"], id=sid, kind="venue", url="https://invalid.invalid"
            ),
        )

    monkeypatch.delenv("TLS_PUBLIC_LOOKUP", raising=False)
    assert request(B).status_code == 403
    assert request(A).status_code == 409
    monkeypatch.setenv("TLS_PUBLIC_LOOKUP", "1")
    assert request(A).json()["status"] == "unknown"
    assert read(client, t)["materials"][0]["cutoff"] == ""


def test_public_reference_network_failure_is_read_only(client, monkeypatch):
    from backend import references

    monkeypatch.setenv("TLS_PUBLIC_LOOKUP", "1")

    def down(url):
        raise httpx.ReadTimeout("private provider error")

    monkeypatch.setattr(references, "fetch", down)
    t = create(client)
    sid = action(
        client, t, "material", place="故宫博物院", date=t["start"], confirmed=True
    )["id"]
    before = read(client, t)
    r = client.post(
        "/api/reference", headers=A, json=dict(trip_id=t["id"], id=sid, kind="venue")
    )
    assert (
        r.status_code == 200
        and r.json()["status"] == "unknown"
        and "provider" not in r.text
        and "cutoff" not in r.json()
    )
    assert read(client, t) == before


def test_public_lookup_cache_and_no_personal_data(monkeypatch):
    from backend import references as ref

    requests = []

    def get(url, **kwargs):
        requests.append(url)
        return httpx.Response(
            200,
            json={"code": "Ok", "routes": [{"duration": 111}]},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(ref.httpx, "get", get)
    monkeypatch.setattr(ref, "monotonic", lambda: 1.0)
    monkeypatch.setattr(ref, "LAST_CALL", {})
    origin = {
        "place": "故宫博物院",
        "id": "private-id",
        "date": "2026-01-03",
        "lat": 11,
        "lng": 22,
    }
    dest = dict(origin, place="景山公园", id="private-2")
    ref._load.cache_clear()
    try:
        first = ref.lookup("walk", dest, origin)
        assert (
            ref.lookup("walk", dest, origin) == first and first["status"] == "advisory"
        )
        assert (
            len(requests) == 1
            and "private" not in requests[0]
            and "2026" not in requests[0]
        )
        assert ref.lookup("walk", origin, dest)["status"] == "unknown"
        assert len(requests) == 1
    finally:
        ref._load.cache_clear()
