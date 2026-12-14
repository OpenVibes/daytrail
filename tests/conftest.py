from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from daytrail_server.app import create_app
from daytrail_server.config import Settings

EMAIL, PASSWORD = "owner@example.com", "correct-horse-battery"


def settings(tmp, **kw) -> Settings:
    kw.setdefault("run_background", False)
    kw.setdefault("ai", False)
    return Settings(data=tmp / "data", **kw)


@pytest.fixture()
def app(tmp_path):
    return create_app(settings(tmp_path))


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        assert r.status_code == 200, r.text
        c.headers["X-Daytrail"] = "1"
        yield c


def key_headers(client, scope="full", name="test key", device_id=None) -> dict:
    body = {"name": name, "scope": scope}
    if device_id is not None:
        body["device_id"] = device_id
    r = client.post("/api/v1/keys", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture()
def device(client):
    """A computer and its scanner key."""
    r = client.post("/api/v1/devices", json={"name": "Home Server", "os": "linux"})
    assert r.status_code == 200, r.text
    return r.json()["device"], r.json()["token"]
