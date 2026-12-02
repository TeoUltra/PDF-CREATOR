"""Estrazione e verifica su un PDF sintetico con contenuto noto (richiede Tesseract)."""
import pytest

from aerodoc import completeness, extraction
from tests.pdfgen import sample_document


@pytest.fixture(scope="module")
def ex():
    return extraction.extract(sample_document(), workers=2)


def test_pagine_e_numerazione(ex):
    assert ex["pagine_pdfium"] == ex["pagine_pdfplumber"] == ex["pagine_estratte"] == 3
    assert [p["nativo"]["numero_stampato"] for p in ex["pagine"]] == ["12-1", "12-2", "12-3"]


def test_avvertenze_trovate_da_entrambi_i_canali(ex):
    p1 = ex["pagine"][0]
    for canale in ("nativo", "ocr"):
        assert [w["tipo"] for w in p1[canale]["avvertenze"]] == ["WARNING", "CAUTION"]


def test_tabella_trovata_da_entrambi_i_canali(ex):
    p1 = ex["pagine"][0]
    nat = completeness.real_tables(p1["nativo"]["tabelle"])
    ocr = completeness.real_ocr_tables(p1["ocr"]["tabelle"], p1["ocr"]["parole_bbox"], [im["bbox"] for im in p1["nativo"]["immagini"]])
    assert len(nat) == 1 and len(ocr) == 1
    assert nat[0]["righe"] == 4 and nat[0]["colonne"] == 3
    assert nat[0]["celle"][2][0] == "Skydrol"


def test_verifica_verde_su_documento_pulito(ex):
    rep = completeness.check(ex)
    codici = [f["codice"] for pg in rep["pagine"] for f in pg["flag"]]
    assert rep["esito"] == "verde", codici
    assert codici == ["PAGINA_BIANCA_INTENZIONALE"]
    assert rep["pagine"][0]["metriche"]["copertura"] > 0.95
