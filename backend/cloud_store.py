"""CloudBase PG Data API adapter; credentials stay on the Python server.

Writes are staged, then committed atomically by a version-checked PG function.
"""

import os
from contextlib import contextmanager
from copy import deepcopy
from threading import RLock

import httpx

_lock = RLock()


class StoreUnavailable(Exception):
    pass


class StoreConflict(Exception):
    pass


class CloudTransaction:
    def __init__(self, client):
        self.client = client
        self.loaded = {}
        self.pending = {}

    def request(self, method, path, **kwargs):
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise StoreUnavailable("云端数据暂时不可用，请稍后重试") from None
        if response.status_code == 409:
            raise StoreConflict("旅行已被其他操作更新，请刷新后重试")
        if not response.is_success:
            raise StoreUnavailable("云端数据暂时不可用，请稍后重试")
        return response

    def get_trip(self, trip_id):
        if trip_id in self.pending:
            return deepcopy(self.pending[trip_id])
        if trip_id not in self.loaded:
            rows = self.request(
                "GET",
                "tonglushu_trips",
                params={
                    "id": "eq." + str(trip_id),
                    "select": "id,body,storage_version",
                },
            ).json()
            self.loaded[trip_id] = rows[0] if rows else None
        row = self.loaded[trip_id]
        return deepcopy(row["body"]) if row else None

    def all_trips(self):
        result = []
        offset = 0
        while True:
            rows = self.request(
                "GET",
                "tonglushu_trips",
                params={
                    "select": "id,body,storage_version",
                    "order": "id.asc",
                    "limit": 100,
                    "offset": offset,
                },
            ).json()
            for row in rows:
                self.loaded.setdefault(row["id"], row)
                result.append(deepcopy(self.pending.get(row["id"], row["body"])))
            if len(rows) < 100:
                return result
            offset += len(rows)

    def save_trip(self, trip):
        if trip["id"] not in self.loaded:
            self.get_trip(trip["id"])
        self.pending[trip["id"]] = deepcopy(trip)

    def commit(self):
        changes = [
            {
                "id": trip_id,
                "body": body,
                "expected": (
                    self.loaded[trip_id]["storage_version"]
                    if self.loaded[trip_id]
                    else -1
                ),
            }
            for trip_id, body in self.pending.items()
            if self.loaded[trip_id] is None or self.loaded[trip_id]["body"] != body
        ]
        if changes:
            self.request("POST", "rpc/tonglushu_commit", json={"changes": changes})


@contextmanager
def transaction():
    env_id = os.environ.get("CLOUDBASE_ENV_ID", "")
    api_key = os.environ.get("CLOUDBASE_APIKEY", "")
    if not env_id or not api_key:
        raise StoreUnavailable("缺少云端数据服务配置")
    # One Python worker; PG versions additionally guard stale writes.
    with _lock, httpx.Client(
        base_url=f"https://{env_id}.api.tcloudbasegateway.com/v1/rdb/rest/",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20,
    ) as client:
        tx = CloudTransaction(client)
        yield tx
        tx.commit()
