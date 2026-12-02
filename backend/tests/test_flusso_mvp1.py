"""Flusso completo MVP-1: upload -> Step 1 -> Step 2 tramite worker, e pagine web."""
import pytest
from fastapi.testclient import TestClient

from aerodoc import worker
from aerodoc.web import app
from tests.pdfgen import sample_document


@pytest.fixture
def client(engine):
    return TestClient(app, headers={"X-Utente": "Mario Rossi"})


def test_flusso_completo(client):
    r = client.post("/progetti", data={"nome": "Idraulica", "modalita": "B"},
                    files={"file": ("idraulica.pdf", sample_document(), "application/pdf")},
                    follow_redirects=False)
    assert r.status_code == 303 and "/progetti/" in r.headers["location"]
    pid = r.headers["location"].split("/progetti/")[1].split("?")[0]

    # Lo Step 2 non può partire prima dello Step 1
    assert client.post(f"/api/progetti/{pid}/step/2/avvia").status_code == 409
    # Gli step non ancora implementati non sono avviabili
    assert client.post(f"/api/progetti/{pid}/step/3/avvia").status_code == 409

    assert client.post(f"/api/progetti/{pid}/step/1/avvia").status_code == 202
    assert client.post(f"/api/progetti/{pid}/step/1/avvia").status_code == 409  # già in corso
    assert worker.run_once() is True
    assert worker.run_once() is False

    assert client.post(f"/api/progetti/{pid}/step/2/avvia").status_code == 202
    assert worker.run_once() is True

    steps = {s["step"]: s for s in client.get(f"/api/progetti/{pid}/pipeline").json()}
    assert steps[1]["stato"] == "passed" and steps[1]["riepilogo"]["pagine"] == 3
    assert steps[2]["stato"] == "passed" and steps[2]["riepilogo"]["esito"] == "verde"
    assert steps[3]["stato"] == "pending"

    report = client.get(f"/api/progetti/{pid}/step/2/report").json()
    assert report["riepilogo"]["tabelle_nativo"] == report["riepilogo"]["tabelle_ocr"] == 1

    for url in ("/", f"/progetti/{pid}", f"/progetti/{pid}/step/1", f"/progetti/{pid}/step/2?filtro=tutte",
                f"/progetti/{pid}/pagina/1", f"/progetti/{pid}/registro"):
        r = client.get(url)
        assert r.status_code == 200, url
    assert "Skydrol" in client.get(f"/progetti/{pid}/pagina/1").text
    png = client.get(f"/progetti/{pid}/immagine/1")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get(f"/progetti/{pid}/immagine/9").status_code == 404

    azioni = [e["azione"] for e in client.get(f"/api/progetti/{pid}/log").json()]
    assert azioni == ["project.create", "document.upload", "step.start", "step.finish",
                      "step.start", "step.finish"]
    assert client.get("/api/log/verifica").json()["integro"]


def test_errore_nello_step_non_blocca_la_pipeline(client, monkeypatch):
    pid = client.post("/api/progetti", json={"name": "X", "mode": "B"}).json()["id"]
    client.post(f"/api/progetti/{pid}/sorgente", files={"file": ("x.pdf", sample_document(), "application/pdf")})
    from aerodoc import steps

    def boom(*a, **k):
        raise RuntimeError("PDF danneggiato")
    monkeypatch.setitem(steps.HANDLERS, 1, boom)
    client.post(f"/api/progetti/{pid}/step/1/avvia")
    worker.run_once()
    s1 = client.get(f"/api/progetti/{pid}/pipeline").json()[0]
    assert s1["stato"] == "failed" and "PDF danneggiato" in s1["riepilogo"]["errore"]
    # Un errore tecnico non si accetta con nota: va rieseguito (nessun report da accettare)
    monkeypatch.undo()
    assert client.post(f"/api/progetti/{pid}/step/1/avvia").status_code == 202


def test_accettazione_con_nota_dalla_pagina_web(client, monkeypatch):
    pid = client.post("/api/progetti", json={"name": "Y", "mode": "B"}).json()["id"]
    client.post(f"/api/progetti/{pid}/sorgente", files={"file": ("y.pdf", sample_document(), "application/pdf")})
    client.post(f"/api/progetti/{pid}/step/1/avvia"); worker.run_once()
    from aerodoc import completeness
    real = completeness.check
    monkeypatch.setattr(completeness, "check", lambda ex: {**real(ex), "esito": "rosso"})
    client.post(f"/api/progetti/{pid}/step/2/avvia"); worker.run_once()
    r = client.post(f"/progetti/{pid}/step/2/accetta", data={"nota": "corta"}, follow_redirects=False)
    assert "err=" in r.headers["location"]
    r = client.post(f"/progetti/{pid}/step/2/accetta",
                    data={"nota": "Le tabelle segnalate sono schemi tecnici verificati a vista"},
                    follow_redirects=False)
    assert "msg=" in r.headers["location"]
    assert client.get(f"/api/progetti/{pid}/pipeline").json()[1]["stato"] == "accepted"
