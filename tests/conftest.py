import pytest
from fastapi.testclient import TestClient

from factory.api import app_for
from factory.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


@pytest.fixture
def client(store):
    with TestClient(
        app_for(store), base_url="http://127.0.0.1", headers={"X-Factory": "local"}
    ) as api:
        yield api


@pytest.fixture
def sign_in(client):
    def redeem(invite):
        return client.post("/api/session", json={k: invite[k] for k in ("name", "code")})

    return redeem
