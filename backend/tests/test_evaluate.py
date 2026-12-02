from aerodoc import completeness, extraction
from aerodoc.evaluate import evaluate
from tests.pdfgen import sample_document

GOLD = {"documento": {}, "pagine": [
    {"pagina": 1, "tabelle": 1, "figure": [],
     "avvertenze": [{"tipo": "WARNING", "inizio": "Release all"}, {"tipo": "CAUTION", "inizio": "Use only"}],
     "frasi_campione": ["Filters remove contaminants that could damage seals", "Skydrol Purple Phosphate"]},
    {"pagina": 3, "tabelle": 0, "figure": [], "avvertenze": [],
     "frasi_campione": ["Accumulators store fluid under pressure"]},
]}


def test_valutazione_su_documento_sintetico():
    ex = extraction.extract(sample_document(), workers=2)
    r = evaluate(GOLD, ex, completeness.check(ex))
    assert r["mancanti_senza_flag"] == 0 and r["estratti_pct"] == 100.0


def test_elemento_perso_senza_flag_viene_contato():
    ex = extraction.extract(sample_document(), workers=2)
    ex["pagine"][2]["nativo"]["testo"] = ""   # testo perso dal nativo…
    rep = completeness.check(ex)
    rep["pagine"][2]["flag"] = []              # …e nessun flag: il caso da intercettare
    assert evaluate(GOLD, ex, rep)["mancanti_senza_flag"] == 1
