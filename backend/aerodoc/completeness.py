"""STEP 2 – Verifica di completezza dell'estrazione (deterministica).

Confronta, pagina per pagina, il canale nativo e il canale OCR dello Step 1 e
produce flag con gravità:
  errore  -> possibile perdita di contenuto: lo step NON è verde finché non viene accettato con nota
  avviso  -> da guardare in revisione, non blocca
  info    -> annotazione (es. pagina bianca intenzionale)

Principio: nessun blocco di contenuto può sparire senza un flag visibile.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .extraction import tokens

CHECKER_VERSION = "1.1"


@dataclass(frozen=True)
class Soglie:
    parole_min_pagina: int = 3          # sotto questa soglia la pagina è "vuota"
    run_mancante_parole: int = 8        # parole OCR consecutive assenti dal nativo = blocco perso
    conf_ocr_affidabile: float = 80.0   # confidenza minima delle parole OCR usate come prova
    conf_ocr_leggibile: float = 60.0    # sotto: pagina illeggibile se manca anche il nativo
    copertura_min: float = 0.90         # quota di parole OCR affidabili ritrovate nel nativo
    quota_assenti_blocco: float = 0.5   # in un blocco "perso", parole assenti anche come singole
    accordo_parser_min: float = 0.95    # parole di PDFium ritrovate da pdfplumber
    testo_in_immagine_min: int = 3      # parole OCR dentro un'immagine, assenti dal nativo


SEVERITA = ("errore", "avviso", "info")

MESSAGGI = {
    "PAGINE_DIVERSE": "Il numero di pagine differisce tra i due motori PDF",
    "ERRORE_ESTRAZIONE": "Un canale di estrazione è fallito su questa pagina",
    "PAGINA_VUOTA": "Pagina senza testo in entrambi i canali",
    "PAGINA_BIANCA_INTENZIONALE": "Pagina bianca intenzionale",
    "SOLO_OCR": "Testo visibile ma non estraibile dal PDF (scansione o caratteri convertiti in tracciati)",
    "ILLEGGIBILE": "Pagina con testo illeggibile: né il PDF né l'OCR danno un testo affidabile",
    "BLOCCO_MANCANTE": "Blocco di testo visibile nella pagina ma assente dall'estrazione nativa",
    "COPERTURA_BASSA": "Molte parole visibili nella pagina non compaiono nell'estrazione nativa",
    "TESTO_IN_IMMAGINE": "Testo dentro un'immagine non estratto come testo",
    "TABELLA_SOLO_NATIVO": "Tabella riconosciuta nel PDF ma non nell'immagine della pagina",
    "TABELLA_SOLO_OCR": "Tabella visibile nella pagina ma non riconosciuta come tabella nel PDF",
    "PARSER_NATIVI_DIVERSI": "I due motori PDF estraggono testi diversi da questa pagina",
    "IMMAGINI_DIVERSE": "Numero di immagini diverso tra i due motori PDF",
    "DIDASCALIE_DIVERSE": "Didascalie diverse tra i due canali",
    "AVVERTENZE_DIVERSE": "WARNING / CAUTION / NOTE diverse tra i due canali",
    "NUMERAZIONE": "Salto nella numerazione stampata delle pagine",
    "DOCUMENTO_SENZA_TESTO": ("Il PDF non contiene testo estraibile nella maggior parte delle pagine "
                              "(scansione o file creato con \"Stampa in PDF\"): tutto il contenuto "
                              "dipende dall'OCR. Se possibile usa il file originale"),
}

_BLANK_RE = re.compile(r"intentionally\s+(left\s+)?blank|lasciata\s+intenzionalmente\s+(in\s+)?bianc", re.I)


@dataclass
class Flag:
    codice: str
    gravita: str
    pagina: int | None
    dettagli: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"codice": self.codice, "gravita": self.gravita, "pagina": self.pagina,
                "messaggio": MESSAGGI[self.codice], "dettagli": self.dettagli}


def _inside(word_bbox: list, box: list, margin: float = 2.0) -> bool:
    cx, cy = (word_bbox[0] + word_bbox[2]) / 2, (word_bbox[1] + word_bbox[3]) / 2
    return box[0] - margin <= cx <= box[2] + margin and box[1] - margin <= cy <= box[3] + margin


def _mentions(text: str, number: str) -> bool:
    return re.search(r"(Figure|Fig\.|Table|Figura|Tabella)\s+" + re.escape(number) + r"\b", text) is not None


def _overlap(a: list, b: list) -> float:
    """Quota dell'area della più piccola tra le due coperta dall'intersezione."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (ix * iy / smaller) if smaller > 0 else 0.0


def real_tables(tables: list[dict]) -> list[dict]:
    """Scarta le "tabelle" che sono in realtà schemi tecnici: una tabella vera ha
    almeno 2 righe e 2 colonne e la maggior parte delle celle con testo."""
    out = []
    for t in tables:
        cells = [c for r in t.get("celle", []) for c in r]
        if t.get("righe", 0) >= 2 and t.get("colonne", 0) >= 2 and cells:
            if sum(1 for c in cells if c) / len(cells) >= 0.6:
                out.append(t)
    return out


def real_ocr_tables(tables: list[dict], ocr_words: list, images: list | None = None) -> list[dict]:
    """Stesso criterio per le griglie trovate nell'immagine della pagina:
    - non devono coincidere con una foto/immagine del PDF;
    - devono contenere testo distribuito su più righe e colonne;
    - quasi ogni fascia tra due linee orizzontali deve contenere testo
      (nei grafici con griglia la maggior parte delle fasce è vuota)."""
    out = []
    for t in tables:
        if any(_overlap(t["bbox"], im) > 0.6 for im in images or []):
            continue
        inside = [w for w in ocr_words if _inside(w[1:5], t["bbox"]) and w[5] >= 60]
        if len(inside) < 6:
            continue
        ys = t.get("righe_y") or []
        bands = list(zip(ys, ys[1:]))
        if bands:
            filled = sum(1 for a, b in bands if any(a <= (w[2] + w[4]) / 2 <= b for w in inside))
            if filled / len(bands) < 0.6:
                continue
        rows = {round(w[2] / 8) for w in inside}
        cols = {round(w[1] / 40) for w in inside}
        if len(rows) >= 2 and len(cols) >= 2:
            out.append(t)
    return out


def _covered_by_sequence(words: list, native_text: str) -> list[bool]:
    """Una parola OCR è "ritrovata" se fa parte di almeno una sequenza di 3 parole
    presente anche nel testo nativo. Più severo del semplice "la parola esiste",
    che sarebbe ingannato dalle parole comuni (the, of, and…)."""
    nat = tokens(native_text)
    tri = {tuple(nat[i:i + 3]) for i in range(len(nat) - 2)}
    seq: list[tuple[int, str]] = [(i, t) for i, w in enumerate(words) for t in tokens(w[0])]
    covered = [False] * len(words)
    for j in range(len(seq) - 2):
        if tuple(t for _, t in seq[j:j + 3]) in tri:
            for i, _ in seq[j:j + 3]:
                covered[i] = True
    return covered


def _check_page(p: dict, s: Soglie) -> tuple[list[Flag], dict]:
    n = p["pagina"]
    flags: list[Flag] = []
    nat, ocr = p.get("nativo"), p.get("ocr")
    if p.get("errori") or nat is None or ocr is None:
        flags.append(Flag("ERRORE_ESTRAZIONE", "errore", n, {"errori": p.get("errori", [])}))
        return flags, {}

    nat_tokens = Counter(tokens(nat["testo"]))
    ocr_words = ocr["parole_bbox"]
    images = [im["bbox"] for im in nat["immagini"]]
    reliable = [w for w in ocr_words if w[5] >= s.conf_ocr_affidabile and tokens(w[0])]

    # --- pagina vuota / solo OCR / illeggibile
    blank_text = _BLANK_RE.search(nat["testo"]) or _BLANK_RE.search(ocr["testo"])
    if nat["parole"] < s.parole_min_pagina and ocr["parole"] < s.parole_min_pagina:
        flags.append(Flag("PAGINA_VUOTA", "avviso", n, {"immagini": len(images)}))
    elif blank_text and nat["parole"] <= 12:
        flags.append(Flag("PAGINA_BIANCA_INTENZIONALE", "info", n))
    elif nat["parole"] < 5 and len(reliable) >= 10:
        flags.append(Flag("SOLO_OCR", "errore", n, {"parole_ocr": ocr["parole"]}))
    elif nat["parole"] < 5 and ocr["parole"] >= s.parole_min_pagina and \
            (ocr["confidenza_media"] or 0) < s.conf_ocr_leggibile:
        flags.append(Flag("ILLEGGIBILE", "errore", n, {"confidenza": ocr["confidenza_media"]}))

    # --- parole OCR non trovate nel nativo: dentro immagini vs nel testo corrente
    def found(word: str) -> bool:
        return all(t in nat_tokens for t in tokens(word))

    in_image_missing = [w for w in reliable if any(_inside(w[1:5], b) for b in images) and not found(w[0])]
    body = [w for w in reliable if not any(_inside(w[1:5], b) for b in images)]
    # Senza testo nativo tutti i confronti per elemento sono conseguenze dello stesso
    # problema (già segnalato da SOLO_OCR/ILLEGGIBILE): non si ripetono.
    no_native_text = any(f.codice in ("SOLO_OCR", "ILLEGGIBILE") for f in flags)
    if len(in_image_missing) >= s.testo_in_immagine_min and not no_native_text:
        flags.append(Flag("TESTO_IN_IMMAGINE", "avviso", n, {
            "parole": len(in_image_missing),
            "esempio": " ".join(w[0] for w in in_image_missing[:20])}))

    covered = _covered_by_sequence(body, nat["testo"])
    runs, cur = [], []
    for w, ok in zip(body, covered):
        if no_native_text:
            break
        if not ok:
            cur.append(w)
        else:
            if len(cur) >= s.run_mancante_parole:
                runs.append(cur)
            cur = []
    if len(cur) >= s.run_mancante_parole:
        runs.append(cur)
    # Una sequenza non ritrovata può essere solo testo in ordine diverso (etichette di
    # schemi): è un blocco perso solo se molte parole mancano anche singolarmente.
    runs = [r for r in runs if sum(1 for w in r if not found(w[0])) / len(r) >= s.quota_assenti_blocco]
    for r in runs:
        flags.append(Flag("BLOCCO_MANCANTE", "errore", n, {
            "parole": len(r), "testo": " ".join(w[0] for w in r)[:300],
            "bbox": [min(w[1] for w in r), min(w[2] for w in r), max(w[3] for w in r), max(w[4] for w in r)]}))

    coverage = (sum(1 for w in body if found(w[0])) / len(body)) if body else 1.0
    if body and len(body) >= 20 and coverage < s.copertura_min and not runs and not no_native_text:
        flags.append(Flag("COPERTURA_BASSA", "avviso", n, {"copertura": round(coverage, 3)}))

    # --- tabelle, immagini, didascalie, avvertenze
    t_nat, t_ocr = real_tables(nat["tabelle"]), real_ocr_tables(ocr["tabelle"], ocr_words, images)
    # Confronto per area, non per numero: due tabelle adiacenti possono essere viste
    # come una sola griglia. Conta solo una tabella che l'altro canale non vede affatto.
    for t in t_nat:
        if not any(_overlap(t["bbox"], o["bbox"]) > 0.5 for o in t_ocr):
            flags.append(Flag("TABELLA_SOLO_NATIVO", "errore", n, {
                "bbox": t["bbox"], "righe": t["righe"], "colonne": t["colonne"]}))
    for o in t_ocr:
        if not any(_overlap(t["bbox"], o["bbox"]) > 0.5 for t in t_nat):
            flags.append(Flag("TABELLA_SOLO_OCR", "errore", n, {"bbox": o["bbox"]}))
    pl_tokens = Counter(tokens(nat.get("testo_pdfplumber", nat["testo"])))
    nat_list = tokens(nat["testo"])
    agree = (sum(1 for t in nat_list if t in pl_tokens) / len(nat_list)) if nat_list else 1.0
    if len(nat_list) >= 20 and agree < s.accordo_parser_min:
        flags.append(Flag("PARSER_NATIVI_DIVERSI", "avviso", n, {"accordo": round(agree, 3)}))
    if len(nat["immagini"]) != nat["immagini_pdfium"]:
        flags.append(Flag("IMMAGINI_DIVERSE", "errore", n,
                          {"pdfplumber": len(nat["immagini"]), "pdfium": nat["immagini_pdfium"]}))
    cap_n = sorted(c["numero"] for c in nat["didascalie"])
    cap_o = sorted(c["numero"] for c in ocr["didascalie"])
    # Le righe vengono spezzate in modo diverso dai due canali: una didascalia conta
    # come persa solo se il suo numero non compare affatto nel testo dell'altro canale.
    only_n = sorted({c for c in cap_n if not _mentions(ocr["testo"], c)})
    only_o = sorted({c for c in cap_o if not _mentions(nat["testo"], c)})
    if (only_n or only_o) and not no_native_text:
        flags.append(Flag("DIDASCALIE_DIVERSE", "avviso", n, {"solo_nativo": only_n, "solo_ocr": only_o}))
    w_n = Counter(w["tipo"] for w in nat["avvertenze"])
    w_o = Counter(w["tipo"] for w in ocr["avvertenze"])
    if w_n != w_o and not no_native_text:
        flags.append(Flag("AVVERTENZE_DIVERSE", "errore", n, {"nativo": dict(w_n), "ocr": dict(w_o)}))

    metrics = {
        "parole_nativo": nat["parole"], "parole_ocr": ocr["parole"],
        "caratteri_nativo": nat["caratteri"], "caratteri_ocr": ocr["caratteri"],
        "confidenza_ocr": ocr["confidenza_media"], "copertura": round(coverage, 3),
        "tabelle_nativo": len(t_nat), "tabelle_ocr": len(t_ocr),
        "immagini": len(nat["immagini"]), "immagini_pdfium": nat["immagini_pdfium"],
        "didascalie": len(cap_n), "avvertenze": sum(w_n.values()),
        "numero_stampato": nat["numero_stampato"] or ocr["numero_stampato"],
    }
    return flags, metrics


def _label_key(label: str | None):
    if not label:
        return None
    if "-" in label:
        prefix, num = label.split("-", 1)
        return prefix, int(num)
    return "", int(label)


def _check_numbering(pages: list[dict]) -> list[Flag]:
    flags, prev = [], None
    for p in pages:
        key = _label_key(p["metriche"].get("numero_stampato")) if p["metriche"] else None
        if key and prev and key[0] == prev[1][0] and key[1] not in (prev[1][1] + 1,) \
                and p["pagina"] == prev[0] + 1:
            flags.append(Flag("NUMERAZIONE", "avviso", p["pagina"], {
                "precedente": f"{prev[1][0]}-{prev[1][1]}".lstrip("-"),
                "attuale": p["metriche"]["numero_stampato"]}))
        if key:
            prev = (p["pagina"], key)
    return flags


def check(extraction: dict, soglie: Soglie | None = None) -> dict:
    s = soglie or Soglie()
    doc_flags: list[Flag] = []
    if extraction["pagine_pdfium"] != extraction["pagine_pdfplumber"]:
        doc_flags.append(Flag("PAGINE_DIVERSE", "errore", None, {
            "pdfium": extraction["pagine_pdfium"], "pdfplumber": extraction["pagine_pdfplumber"]}))
    pages = []
    for p in extraction["pagine"]:
        f, m = _check_page(p, s)
        pages.append({"pagina": p["pagina"], "metriche": m, "flag": [x.as_dict() for x in f]})
    no_text = sum(1 for pg in pages if any(f["codice"] in ("SOLO_OCR", "ILLEGGIBILE") for f in pg["flag"]))
    with_content = sum(1 for pg in pages if not any(
        f["codice"] in ("PAGINA_VUOTA", "PAGINA_BIANCA_INTENZIONALE") for f in pg["flag"]))
    if with_content and no_text / with_content >= 0.5:
        doc_flags.append(Flag("DOCUMENTO_SENZA_TESTO", "errore", None,
                              {"pagine_senza_testo": no_text, "pagine_con_contenuto": with_content}))
    for f in _check_numbering(pages):
        next(pg for pg in pages if pg["pagina"] == f.pagina)["flag"].append(f.as_dict())

    all_flags = [f.as_dict() for f in doc_flags] + [f for pg in pages for f in pg["flag"]]
    by_sev = Counter(f["gravita"] for f in all_flags)
    by_code = Counter(f["codice"] for f in all_flags)
    tot = lambda k: sum(pg["metriche"].get(k, 0) or 0 for pg in pages)  # noqa: E731
    return {
        "versione_verifica": CHECKER_VERSION,
        "soglie": s.__dict__,
        "esito": "verde" if by_sev["errore"] == 0 else "rosso",
        "riepilogo": {
            "pagine": extraction["pagine_pdfium"],
            "pagine_con_flag": sum(1 for pg in pages if pg["flag"]),
            "flag_per_gravita": {k: by_sev.get(k, 0) for k in SEVERITA},
            "flag_per_codice": dict(by_code.most_common()),
            "parole_nativo": tot("parole_nativo"), "parole_ocr": tot("parole_ocr"),
            "tabelle_nativo": tot("tabelle_nativo"), "tabelle_ocr": tot("tabelle_ocr"),
            "immagini": tot("immagini"), "avvertenze": tot("avvertenze"),
            "didascalie": tot("didascalie"),
        },
        "flag_documento": [f.as_dict() for f in doc_flags],
        "pagine": pages,
    }
