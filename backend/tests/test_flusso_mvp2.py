"""Flusso MVP-2, Modalità A: licenza -> Step 1-2 -> Step 3 (trascrizione) -> Step 4 (riscrittura).

Il modello AI è simulato e "legge" il testo estratto che riceve, come farebbe quello vero.
"""
import re

import pytest
from fastapi.testclient import TestClient

from aerodoc import llm, worker
from aerodoc.web import app
from tests.pdfgen import TEXT, sample_document

LICENZA = b"%PDF-1.4\nDichiarazione di titolarita dei diritti\n%%EOF"


@pytest.fixture
def client(engine):
    return TestClient(app, headers={"X-Utente": "Mario Rossi"})


def modello_finto(**kw):
    kw["consumo"].chiamate += 1
    kw["consumo"].costo_usd += 0.01
    testo = next(c["text"] for c in kw["contenuto"] if c["type"] == "text")
    if "Transcribe the page" in testo:
        estratto = re.search(r"<extracted_text>\n(.*)\n</extracted_text>", testo, re.S).group(1)
        righe = [l for l in estratto.splitlines() if l.strip()]
        frasi = [l for l in righe if l.startswith(("The", "A ", "Filters", "Accumulators"))]
        blocchi = [{"tipo": "paragrafo", "testo": " ".join(frasi), "celle": [],
                    "concetti": ["A pump delivers fluid under pressure"]}]
        blocchi += [{"tipo": "avvertenza" if l.startswith("WARNING") else "attenzione", "testo": l,
                     "celle": [], "concetti": []} for l in righe if l.startswith(("WARNING", "CAUTION"))]
        if "Skydrol" in estratto:
            blocchi.append({"tipo": "tabella", "testo": "", "concetti": [], "celle": [
                ["Fluid", "Colour", "Base"], ["MIL-H-5606", "Red", "Mineral"],
                ["Skydrol", "Purple", "Phosphate"], ["Castor", "Blue", "Vegetable"]]})
        return {"tipo_pagina": "contenuto", "blocchi": blocchi}
    # Riscrittura: sostituzioni di parole comuni, valori e sigle invariati
    import json
    blocchi = json.loads(testo.split("Blocks to reword (JSON):\n", 1)[1].split("\n\nYour previous", 1)[0])
    sost = {"transmits": "conveys", "stores": "holds", "delivers": "sends", "remove": "eliminate",
            "Release": "Relieve", "Use only": "Only use"}
    out = []
    for b in blocchi:
        t = b["testo"]
        for a, z in sost.items():
            t = t.replace(a, z)
        out.append({"id": b["id"], "testo": t})
    return {"blocchi": out}


def test_flusso_modalita_a(client, monkeypatch):
    monkeypatch.setattr(llm, "chiama_json", modello_finto)
    # Senza dichiarazione e licenza la Modalità A non si crea
    r = client.post("/progetti", data={"nome": "A109", "modalita": "A"},
                    files={"file": ("a109.pdf", sample_document(), "application/pdf")}, follow_redirects=False)
    assert "err=" in r.headers["location"]

    r = client.post("/progetti", data={"nome": "A109", "modalita": "A", "dichiaro": "1"},
                    files={"file": ("a109.pdf", sample_document(), "application/pdf"),
                           "licenza": ("licenza.pdf", LICENZA, "application/pdf")}, follow_redirects=False)
    assert "msg=" in r.headers["location"]
    pid = r.headers["location"].split("/progetti/")[1].split("?")[0]

    for step in (1, 2):
        assert client.post(f"/api/progetti/{pid}/step/{step}/avvia").status_code == 202
        assert worker.run_once()
    est = client.get(f"/api/progetti/{pid}/stima-costi").json()
    assert est["pagine_ai"] == 2  # la pagina bianca intenzionale non va al modello

    assert client.post(f"/api/progetti/{pid}/step/4/avvia").status_code == 409  # prima lo Step 3
    assert client.post(f"/api/progetti/{pid}/step/3/avvia").status_code == 202
    assert worker.run_once()
    steps = {s["step"]: s for s in client.get(f"/api/progetti/{pid}/pipeline").json()}
    assert steps[3]["stato"] == "passed", steps[3]["riepilogo"]
    assert steps[3]["riepilogo"]["pagine_trascritte"] == 2 and steps[3]["riepilogo"]["costo_usd"] > 0

    assert client.post(f"/api/progetti/{pid}/step/4/avvia").status_code == 202
    assert worker.run_once()
    steps = {s["step"]: s for s in client.get(f"/api/progetti/{pid}/pipeline").json()}
    assert steps[4]["stato"] == "passed", steps[4]["riepilogo"]
    rep = client.get(f"/api/progetti/{pid}/step/4/report").json()
    blocchi = {b["tipo"]: b for b in rep["pagine"][0]["blocchi"]}
    assert "conveys" in blocchi["paragrafo"]["testo"] and blocchi["paragrafo"]["variazione"] > 0
    assert blocchi["tabella"]["celle"][2][0] == "Skydrol" and not blocchi["tabella"]["riscritto"]
    assert blocchi["avvertenza"]["testo"].startswith("WARNING")

    for url in (f"/progetti/{pid}", f"/progetti/{pid}/step/3?filtro=tutte", f"/progetti/{pid}/step/4?filtro=tutte",
                f"/progetti/{pid}/confronto/1", f"/progetti/{pid}/confronto/2"):
        assert client.get(url).status_code == 200, url
    pagina = client.get(f"/progetti/{pid}/confronto/1").text
    assert "<mark>conveys</mark>" in pagina and "Skydrol" in pagina

    azioni = [e["azione"] for e in client.get(f"/api/progetti/{pid}/log").json()]
    assert azioni[:3] == ["project.create", "license.declare", "document.upload"]
    assert client.get("/api/log/verifica").json()["integro"]


def test_modalita_a_richiede_licenza_per_lo_step_1(client):
    pid = client.post("/api/progetti", json={"name": "X", "mode": "A"}).json()["id"]
    client.post(f"/api/progetti/{pid}/sorgente", files={"file": ("x.pdf", sample_document(), "application/pdf")})
    r = client.post(f"/api/progetti/{pid}/step/1/avvia")
    assert r.status_code == 409 and "licenza" in r.json()["detail"]
    r = client.post(f"/api/progetti/{pid}/licenza", files={"file": ("l.pdf", LICENZA, "application/pdf")})
    assert r.status_code == 422  # manca la dichiarazione
    r = client.post(f"/api/progetti/{pid}/licenza?dichiaro=true", files={"file": ("l.txt", b"ciao", "text/plain")})
    assert r.status_code == 415
    r = client.post(f"/api/progetti/{pid}/licenza?dichiaro=true", files={"file": ("l.pdf", LICENZA, "application/pdf")})
    assert r.status_code == 201
    assert client.post(f"/api/progetti/{pid}/step/1/avvia").status_code == 202


def test_modalita_b_non_ha_ancora_step_ai(client):
    pid = client.post("/api/progetti", json={"name": "X", "mode": "B"}).json()["id"]
    r = client.post(f"/api/progetti/{pid}/licenza?dichiaro=true", files={"file": ("l.pdf", LICENZA, "application/pdf")})
    assert r.status_code == 409
