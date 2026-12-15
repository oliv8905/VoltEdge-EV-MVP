"""Tests for HTTP-laget. Bruger FastAPIs TestClient (kræver httpx fra requirements-dev)."""
import pytest
from fastapi.testclient import TestClient

from voltedge.main import app
from voltedge.monitoring.api import get_service
from voltedge.monitoring.application.service import TelemetryService

NOEGLE = "test-noegle"
BODY = {"charger_id": "CP-1", "timestamp": "2026-02-01T00:00:00Z",
        "power_kw": 7.0, "voltage_v": 400.0}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("API_KEY", NOEGLE)
    service = TelemetryService()  # uden model: kun fejlkode-alarmer
    app.dependency_overrides[get_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_uden_noegle_afvises(client):
    assert client.post("/telemetry", json=BODY).status_code == 401


def test_forkert_noegle_afvises(client):
    r = client.post("/telemetry", json=BODY, headers={"X-API-Key": "forkert"})
    assert r.status_code == 401


def test_gyldig_maaling_accepteres(client):
    r = client.post("/telemetry", json=BODY, headers={"X-API-Key": NOEGLE})
    assert r.status_code == 200
    assert r.json()["alarm_opened"] is False


def test_fejlkode_aabner_alarm(client):
    body = {**BODY, "error_code": "401"}
    r = client.post("/telemetry", json=body, headers={"X-API-Key": NOEGLE})
    assert r.json()["alarm_opened"] is True and r.json()["charger_status"] == "faulted"


def test_urealistisk_spaending_giver_422(client):
    body = {**BODY, "voltage_v": 9999.0}
    r = client.post("/telemetry", json=body, headers={"X-API-Key": NOEGLE})
    assert r.status_code == 422


def test_uden_konfigureret_noegle_fejler_lukket(client, monkeypatch):
    monkeypatch.delenv("API_KEY")
    r = client.post("/telemetry", json=BODY, headers={"X-API-Key": NOEGLE})
    assert r.status_code == 503
