import pytest
from fastapi.testclient import TestClient
from backend import store
from backend.app import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", str(tmp_path / "test.sqlite"))
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    with TestClient(app) as c:
        yield c
