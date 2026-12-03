import pytest

from aerodoc.config import get_settings
from fastapi.testclient import TestClient

from aerodoc.api import app


@pytest.fixture
def client(engine):
    return TestClient(app, headers={"X-Utente": "Mario Rossi"})


def test_flusso_base(client):
    r = client.post("/api/progetti", json={"name": "ATR 72 - Modulo 11", "mode": "B"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]

    r = client.post(f"/api/progetti/{pid}/sorgente",
                    files={"file": ("manuale.pdf", b"%PDF-1.7\n...", "application/pdf")})
    assert r.status_code == 201
    r = client.post(f"/api/progetti/{pid}/sorgente",
                    files={"file": ("altro.pdf", b"%PDF-1.7\n", "application/pdf")})
    assert r.status_code == 409

    steps = client.get(f"/api/progetti/{pid}/pipeline").json()
    assert len(steps) == 10 and all(s["stato"] == "pending" for s in steps)

    log = client.get(f"/api/progetti/{pid}/log").json()
    assert [e["azione"] for e in log] == ["project.create", "document.upload"]
    assert log[0]["utente"] == "Mario Rossi"
    assert client.get("/api/log/verifica").json()["integro"] is True


def test_modalita_disattivata(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enabled_modes", ["A"])
    r = client.post("/api/progetti", json={"name": "X", "mode": "B"})
    assert r.status_code == 422 and "non è disponibile" in r.text


def test_rifiuta_file_non_pdf(client):
    pid = client.post("/api/progetti", json={"name": "X", "mode": "B"}).json()["id"]
    r = client.post(f"/api/progetti/{pid}/sorgente",
                    files={"file": ("x.pdf", b"MZ\x90 eseguibile", "application/pdf")})
    assert r.status_code == 415
