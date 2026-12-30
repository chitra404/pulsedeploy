import pytest
from fastapi.testclient import TestClient

from app.main import app

KEY = "test-key-that-is-long-enough-123"
BODY = {"app_name": "demo", "image": "ghcr.io/example/demo:1.0"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("API_KEY", KEY)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("DRY_RUN", "true")
    with TestClient(app, headers={"X-API-Key": KEY}) as test_client:
        yield test_client


def test_health_and_ready(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


@pytest.mark.parametrize("key", ["", "wrong"])
def test_rejects_bad_key(client, key):
    assert client.post("/deployments", json=BODY, headers={"X-API-Key": key}).status_code == 401


def test_create_then_fetch(client):
    created = client.post("/deployments", json=BODY)
    assert created.status_code == 202

    saved = client.get(f"/deployments/{created.json()['id']}").json()
    assert saved["status"] == "healthy"
    assert len(client.get("/deployments").json()) == 1
    assert 'status="healthy"} 1' in client.get("/metrics").text


@pytest.mark.parametrize(
    "change",
    [
        {"app_name": "Bad_Name"},
        {"app_name": "ends-with-"},
        {"image": "evil.example.com/x:1"},
        {"replicas": 50},
        {"environment": "moon"},
        {"extra": "field"},
    ],
)
def test_rejects_bad_input(client, change):
    assert client.post("/deployments", json=BODY | change).status_code == 422


def test_one_rollout_at_a_time(client):
    from app.models import DeploymentCreate

    client.app.state.store.create(DeploymentCreate(**BODY))  # left in "requested"
    assert client.post("/deployments", json=BODY).status_code == 409


def test_missing_deployment(client):
    assert client.get("/deployments/999").status_code == 404


def test_refuses_to_start_without_a_key(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(RuntimeError), TestClient(app):
        pass
