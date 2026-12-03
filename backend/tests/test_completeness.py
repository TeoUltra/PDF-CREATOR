"""Regole dello Step 2 su estrazioni costruite a mano: ogni perdita deve generare un flag."""
import copy

from aerodoc.completeness import check


def word(t, x, y, conf=95):
    return [t, x, y, x + 8 * len(t), y + 10, conf]


BODY = "the hydraulic pump delivers fluid under pressure to the actuators of the landing gear system".split()


def page(n=1, native_text=" ".join(BODY), ocr_words=None, **over):
    ocr_words = ocr_words if ocr_words is not None else [word(t, 50 + 40 * (i % 10), 100 + 14 * (i // 10))
                                                         for i, t in enumerate(BODY)]
    p = {"pagina": n, "errori": [], "dimensioni_pt": [595, 842],
         "nativo": {"testo": native_text, "parole": len(native_text.split()), "caratteri": len(native_text),
                    "parole_bbox": [], "tabelle": [], "immagini": [], "immagini_pdfium": 0,
                    "didascalie": [], "avvertenze": [], "numero_stampato": f"5-{n}"},
         "ocr": {"testo": " ".join(w[0] for w in ocr_words), "parole": len(ocr_words),
                 "caratteri": sum(len(w[0]) for w in ocr_words), "confidenza_media": 93.0,
                 "parole_bbox": ocr_words, "tabelle": [], "didascalie": [], "avvertenze": [],
                 "numero_stampato": f"5-{n}"}}
    for k, v in over.items():
        canale, campo = k.split("__")
        p[canale][campo] = v
    return p


def doc(*pages, pdfium=None):
    n = len(pages)
    return {"pagine_pdfium": pdfium or n, "pagine_pdfplumber": n, "pagine": list(pages)}


def codes(rep):
    return [f["codice"] for pg in rep["pagine"] for f in pg["flag"]] + [f["codice"] for f in rep["flag_documento"]]


def test_pagina_coerente_nessun_flag():
    rep = check(doc(page()))
    assert rep["esito"] == "verde" and codes(rep) == []


def test_blocco_di_testo_perso_dal_nativo():
    lost = "never exceed the maximum system pressure shown on the placard near the reservoir".split()
    ocr = [word(t, 50 + 40 * (i % 10), 100 + 14 * (i // 10)) for i, t in enumerate(BODY + lost)]
    rep = check(doc(page(ocr_words=ocr)))
    assert "BLOCCO_MANCANTE" in codes(rep) and rep["esito"] == "rosso"
    flag = rep["pagine"][0]["flag"][0]
    assert "maximum system pressure" in flag["dettagli"]["testo"]


def test_testo_dentro_immagine_segnalato_non_bloccante():
    labels = [word(t, 320, 500 + 14 * i) for i, t in enumerate(["reservoir", "pump", "selector", "valve"])]
    ocr = [word(t, 50 + 40 * (i % 10), 100 + 14 * (i // 10)) for i, t in enumerate(BODY)] + labels
    p = page(ocr_words=ocr, nativo__immagini=[{"bbox": [300, 480, 500, 600], "pixel": []}],
             nativo__immagini_pdfium=1)
    rep = check(doc(p))
    assert codes(rep) == ["TESTO_IN_IMMAGINE"] and rep["esito"] == "verde"


def test_pagina_scansionata_solo_ocr():
    # Una pagina scansionata in un documento per il resto nativo: flag sulla pagina,
    # nessun flag di documento.
    rep = check(doc(page(1), page(2), page(3, native_text="", nativo__parole=0)))
    assert codes(rep) == ["SOLO_OCR"]


def test_documento_senza_testo_non_ripete_i_flag_derivati():
    # PDF creato con "Stampa in PDF": nessun testo nativo. Avvertenze e didascalie
    # trovate dall'OCR non generano flag aggiuntivi: basta SOLO_OCR per pagina
    # più un flag di documento.
    pages = [page(i, native_text="", nativo__parole=0,
                  ocr__avvertenze=[{"tipo": "WARNING", "testo": "x"}],
                  ocr__didascalie=[{"numero": "12", "testo": "Figure 12"}])
             for i in (1, 2)]
    rep = check(doc(*pages))
    assert codes(rep) == ["SOLO_OCR", "SOLO_OCR", "DOCUMENTO_SENZA_TESTO"]
    assert rep["esito"] == "rosso"


def test_pagina_illeggibile():
    ocr = [word("x#", 50 + 10 * i, 100, conf=30) for i in range(10)]
    rep = check(doc(page(native_text="", nativo__parole=0, ocr_words=ocr, ocr__confidenza_media=31.0)))
    assert "ILLEGGIBILE" in codes(rep)


def test_pagina_vuota_e_bianca_intenzionale():
    vuota = page(native_text="", nativo__parole=0, ocr_words=[])
    bianca = page(2, native_text="This page intentionally left blank",
                  ocr_words=[word(t, 50 + 50 * i, 400) for i, t in enumerate("This page intentionally left blank".split())])
    rep = check(doc(vuota, bianca))
    assert codes(rep) == ["PAGINA_VUOTA", "PAGINA_BIANCA_INTENZIONALE"] and rep["esito"] == "verde"


def test_avvertenza_persa_da_un_canale():
    p = page(nativo__avvertenze=[{"tipo": "WARNING", "testo": "x"}], ocr__avvertenze=[])
    assert codes(check(doc(p))) == ["AVVERTENZE_DIVERSE"]


def test_schema_tecnico_non_conta_come_tabella():
    schema = {"bbox": [0, 0, 10, 10], "righe": 5, "colonne": 4, "celle": [["", "", "", "x"]] * 5}
    vera = {"bbox": [0, 0, 10, 10], "righe": 3, "colonne": 2, "celle": [["a", "b"], ["c", "d"], ["e", ""]]}
    assert codes(check(doc(page(nativo__tabelle=[schema])))) == []
    assert codes(check(doc(page(nativo__tabelle=[vera])))) == ["TABELLA_SOLO_NATIVO"]


def test_immagini_diverse_tra_i_motori():
    p = page(nativo__immagini=[{"bbox": [0, 0, 1, 1], "pixel": []}], nativo__immagini_pdfium=2)
    assert codes(check(doc(p))) == ["IMMAGINI_DIVERSE"]


def test_conteggio_pagine_diverso():
    assert "PAGINE_DIVERSE" in codes(check(doc(page(), pdfium=2)))


def test_salto_di_numerazione():
    p3 = page(2, nativo__numero_stampato="5-3", ocr__numero_stampato="5-3")
    assert codes(check(doc(page(), p3))) == ["NUMERAZIONE"]


def test_tabelle_confrontate_per_area_non_per_numero():
    cells = [["a", "b"], ["c", "d"], ["e", "f"]]
    t1 = {"bbox": [50, 100, 300, 200], "righe": 3, "colonne": 2, "celle": cells}
    t2 = {"bbox": [50, 210, 300, 300], "righe": 3, "colonne": 2, "celle": cells}
    grid_words = [word(f"v{i}", 60 + 60 * (i % 4), 110 + 20 * (i // 4)) for i in range(40)]
    ocr = [word(t, 50 + 40 * (i % 10), 400 + 14 * (i // 10)) for i, t in enumerate(BODY)] + grid_words
    nat_text = " ".join(BODY) + " " + " ".join(w[0] for w in grid_words)
    # Una sola griglia OCR che copre entrambe le tabelle native: nessun flag
    p = page(native_text=nat_text, ocr_words=ocr, nativo__tabelle=[t1, t2],
             ocr__tabelle=[{"bbox": [45, 95, 305, 305]}])
    assert codes(check(doc(p))) == []
    # Griglia con testo vista solo dall'OCR: tabella non riconosciuta nel PDF
    p = page(native_text=nat_text, ocr_words=ocr, ocr__tabelle=[{"bbox": [45, 95, 305, 305]}])
    assert codes(check(doc(p))) == ["TABELLA_SOLO_OCR"]


def test_motori_pdf_in_disaccordo():
    long_text = " ".join(BODY * 2)
    p = page(native_text=long_text, nativo__testo_pdfplumber="the hydraulic pump")
    assert codes(check(doc(p))) == ["PARSER_NATIVI_DIVERSI"]
