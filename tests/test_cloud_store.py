import json

import httpx
import pytest

from backend.cloud_store import CloudTransaction, StoreConflict, StoreUnavailable


def test_stages_changes_and_uses_read_version():
    calls = []

    def handle(req):
        calls.append(req)
        if req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "a",
                        "body": {"id": "a", "name": "原旅行"},
                        "storage_version": 9,
                    }
                ],
            )
        assert req.url.path.endswith("/rpc/tonglushu_commit")
        changes = json.loads(req.content)["changes"]
        assert changes == [
            {"id": "a", "body": {"id": "a", "name": "已修改"}, "expected": 9}
        ]
        return httpx.Response(204)

    with httpx.Client(
        base_url="https://example.test/", transport=httpx.MockTransport(handle)
    ) as client:
        tx = CloudTransaction(client)
        trip = tx.get_trip("a")
        trip["name"] = "已修改"
        tx.save_trip(trip)
        assert len(calls) == 1  # No write before the transaction commits.
        assert tx.get_trip("a")["name"] == "已修改"
        tx.commit()
        assert len(calls) == 2


def test_stale_writer_conflicts_without_overwriting():
    def handle(req):
        return (
            httpx.Response(200, json=[])
            if req.method == "GET"
            else httpx.Response(409, json={"code": "PT409"})
        )

    with httpx.Client(
        base_url="https://example.test/", transport=httpx.MockTransport(handle)
    ) as client:
        tx = CloudTransaction(client)
        tx.save_trip({"id": "new"})
        with pytest.raises(StoreConflict):
            tx.commit()


def test_platform_failures_never_expose_platform_payload():
    def handle(req):
        return httpx.Response(403, text="sensitive platform diagnostic")

    with httpx.Client(
        base_url="https://example.test/", transport=httpx.MockTransport(handle)
    ) as client:
        with pytest.raises(StoreUnavailable) as exc:
            CloudTransaction(client).get_trip("a")
        assert "sensitive" not in str(exc.value)


def test_transaction_exception_does_not_commit(monkeypatch):
    from backend import cloud_store

    writes = []
    client = httpx.Client(
        base_url="https://example.test/",
        transport=httpx.MockTransport(
            lambda req: (writes.append(req) or httpx.Response(200, json=[]))
        ),
    )
    monkeypatch.setenv("CLOUDBASE_ENV_ID", "test")
    monkeypatch.setenv("CLOUDBASE_APIKEY", "server-only")
    monkeypatch.setattr(cloud_store.httpx, "Client", lambda **kw: client)
    with pytest.raises(ValueError), cloud_store.transaction() as tx:
        tx.save_trip({"id": "new"})
        raise ValueError("cancel")
    assert all(req.method == "GET" for req in writes)
