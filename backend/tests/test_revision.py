"""Modalità A: controlli deterministici attorno alla trascrizione e alla riscrittura.

Il modello AI è simulato: i test verificano che ogni errore del modello venga intercettato.
"""
from collections import Counter

import pytest

from aerodoc import llm, revision
from aerodoc.revision import controlla_blocco, mancanti, protetti, riconcilia


def test_valori_protetti():
    t = "Check BATT HOT light. Torque the PW206 nut to 28 Nm (P/N 109-0800-01) within 0.25 mm."
    p = protetti(t)
    assert {"BATT", "HOT", "PW206", "109-0800-01"} <= p
    assert "Check" not in p and "light" not in p


def test_mancanti_trova_numeri_e_codici_cambiati():
    orig = "The #1 DC GEN supplies 28 V DC up to 160 A on the PW206 engine."
    ok = "On the PW206 engine, the #1 DC GEN provides 28 V DC with a maximum of 160 A."
    assert mancanti(orig, ok) == []
    bad = "On the PW207 engine the generator provides 28 V DC with a maximum of 150 A."
    miss = mancanti(orig, bad)
    assert "PW206" in miss and "#160" in miss and "GEN" in miss


def test_controllo_blocco_elenco_e_avvertenza():
    elenco = {"tipo": "elenco", "testo": "- Open the door\n- Remove the panel\n- Check the filter"}
    assert controlla_blocco(elenco, "- Unlatch the door\n- Take off the panel\n- Inspect the filter") == []
    assert any("voci" in p for p in controlla_blocco(elenco, "- Unlatch the door and take off the panel\n- Inspect the filter"))
    warn = {"tipo": "avvertenza", "testo": "WARNING: Disconnect the battery before working on the BATT bus."}
    assert any("WARNING" in p for p in controlla_blocco(warn, "Disconnect the battery first when working on the BATT bus."))


def test_riconcilia_segnala_numero_inventato_e_testo_perso():
    rif = ("The starter generator supplies 28 V DC. Each generator is rated at 160 A. "
           "The battery is a 24 V nickel cadmium unit installed in the nose compartment and "
           "it supplies the essential bus when both generators are off line during flight.")
    tr = {"tipo_pagina": "contenuto", "blocchi": [
        {"tipo": "paragrafo", "testo": "The starter generator supplies 28 V DC. Each generator is rated at 180 A.",
         "celle": [], "concetti": []}]}
    flags, m = riconcilia(tr, rif, "ocr", Counter())
    codes = {f["codice"]: f for f in flags}
    assert codes["NUMERO_NON_NEL_SORGENTE"]["dettagli"]["numeri"] == ["180"]
    assert "TRASCRIZIONE_INCOMPLETA" in codes and m["copertura"] < 0.6


def test_riconcilia_pagina_indice_non_controllata():
    flags, _ = riconcilia({"tipo_pagina": "indice", "blocchi": []}, "CHAPTER 24 ..... 243", "ocr", Counter())
    assert flags == []


def test_righe_ripetute_tolte_dal_riferimento():
    temi = ["rotors", "doors", "fuel", "hydraulics", "landing gear", "lights", "engine", "cabin", "avionics", "skids"]
    pagine = [f"International Aviation Training\nEd.0 Rev.0 - page {i}\nThis page is about {t}" for i, t in enumerate(temi)]
    rip = revision.righe_ripetute(pagine)
    page = {"nativo": {"parole": 12, "testo": pagine[3]}, "ocr": {}}
    rif, completo, canale = revision.testo_riferimento(page, rip)
    assert canale == "nativo" and rif == "This page is about hydraulics" and completo == pagine[3]


def _pagina3(n, blocchi):
    return {"pagina": n, "tipo_pagina": "contenuto", "flag": [], "metriche": {},
            "blocchi": [{"id": f"p{n}-b{i + 1}", "celle": [], "concetti": [], "protetti": [], **b}
                        for i, b in enumerate(blocchi)]}


def test_riscrittura_rifatta_se_perde_un_valore(monkeypatch):
    step3 = {"pagine": [_pagina3(1, [
        {"tipo": "titolo", "testo": "CHAPTER 24 - ELECTRICAL POWER"},
        {"tipo": "paragrafo", "testo": "Each DC generator is rated at 160 A and supplies 28 V to the main bus."},
    ])]}
    risposte = [
        {"blocchi": [{"id": "p1-b2", "testo": "Every DC generator is rated for 150 A and feeds 28 V into the main bus."}]},
        {"blocchi": [{"id": "p1-b2", "testo": "Every DC generator is rated for 160 A and feeds 28 V into the main bus."}]},
    ]
    chiamate = []

    def finto(**kw):
        chiamate.append(kw["contenuto"][0]["text"])
        kw["consumo"].chiamate += 1
        return risposte[len(chiamate) - 1]
    monkeypatch.setattr(llm, "chiama_json", finto)
    rep = revision.riscrivi(step3, "en", "claude-opus-5-5", "medium", 2, lambda d, t: None)
    assert rep["esito"] == "verde" and len(chiamate) == 2
    assert "160" in chiamate[1] and "previous version" in chiamate[1]
    b = rep["pagine"][0]["blocchi"]
    assert b[0]["testo"] == "CHAPTER 24 - ELECTRICAL POWER" and not b[0]["riscritto"]   # titolo invariato
    assert b[1]["riscritto"] and 0 < b[1]["variazione"] < 1 and "160 A" in b[1]["testo"]
    assert b[1]["testo_originale"].startswith("Each DC generator")


def test_riscrittura_non_conforme_dopo_due_tentativi(monkeypatch):
    step3 = {"pagine": [_pagina3(1, [{"tipo": "paragrafo", "testo": "Limit the TOT to 810 degrees during start."}])]}
    monkeypatch.setattr(llm, "chiama_json", lambda **kw: {"blocchi": [
        {"id": "p1-b1", "testo": "During start keep the turbine temperature below the limit."}]})
    rep = revision.riscrivi(step3, "en", "claude-opus-5-5", "medium", 1, lambda d, t: None)
    assert rep["esito"] == "rosso"
    f = rep["pagine"][0]["flag"][0]
    assert f["codice"] == "RISCRITTURA_NON_CONFORME" and "810" in f["dettagli"]["problemi"][0]


def test_errore_fatale_interrompe_lo_step(monkeypatch):
    step3 = {"pagine": [_pagina3(n, [{"tipo": "paragrafo", "testo": "Some text here."}]) for n in (1, 2, 3)]}

    def finto(**kw):
        raise llm.LLMError("Chiave API Anthropic non valida o mancante", fatale=True)
    monkeypatch.setattr(llm, "chiama_json", finto)
    with pytest.raises(llm.LLMError, match="Chiave API"):
        revision.riscrivi(step3, "en", "claude-opus-5-5", "medium", 2, lambda d, t: None)


def test_errore_su_una_pagina_diventa_flag(monkeypatch):
    step3 = {"pagine": [_pagina3(n, [{"tipo": "paragrafo", "testo": f"Text of page {n} here."}]) for n in (1, 2)]}

    def finto(**kw):
        if "page 2" in kw["contenuto"][0]["text"]:
            raise llm.LLMError("Il modello ha rifiutato la richiesta")
        return {"blocchi": [{"id": "p1-b1", "testo": "Here is the text of page 1."}]}
    monkeypatch.setattr(llm, "chiama_json", finto)
    rep = revision.riscrivi(step3, "en", "claude-opus-5-5", "medium", 2, lambda d, t: None)
    assert rep["esito"] == "rosso" and rep["riepilogo"]["flag_per_codice"] == {"ERRORE_AI": 1}


def test_consumo_calcola_il_costo():
    class U:
        input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 1_000_000, 100_000, 0, 0
    c = llm.Consumo()
    assert c.aggiungi("claude-opus-5-5", U()) == pytest.approx(4.0 + 2.0)
    assert c.as_dict()["chiamate"] == 1 and c.as_dict()["modelli"] == {"claude-opus-5-5": 1}


def test_stima_costo_esclude_pagine_bianche():
    page = lambda n, w: {"pagina": n, "dimensioni_pt": [792, 612],  # noqa: E731
                         "nativo": {"parole": 0, "caratteri": 0}, "ocr": {"parole": w, "caratteri": 6 * w}}
    s1 = {"pagine": [page(1, 300), page(2, 3), page(3, 300)]}
    s2 = {"pagine": [{"pagina": 1, "flag": []},
                     {"pagina": 2, "flag": [{"codice": "PAGINA_BIANCA_INTENZIONALE"}]},
                     {"pagina": 3, "flag": []}]}
    est = revision.stima_costo(s1, s2, "claude-opus-5-5", "claude-opus-5-5")
    assert est["pagine_ai"] == 2 and 0.05 < est["totale_usd"] < 0.5
    assert est["minimo_usd"] < est["totale_usd"] < est["massimo_usd"]
