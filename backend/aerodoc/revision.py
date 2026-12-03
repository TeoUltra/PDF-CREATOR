"""Modalità A – revisione di un documento di cui si hanno i diritti.

STEP 3 (lista di controllo): per ogni pagina il modello trascrive il contenuto in
blocchi (titoli, paragrafi, elenchi, avvertenze, tabelle, didascalie) e ne elenca i
concetti. La trascrizione è poi confrontata, in modo deterministico, con il testo
estratto dallo Step 1 (nativo o OCR): numeri e codici che non compaiono nel sorgente
sono errori, parole del sorgente assenti dalla trascrizione abbassano la copertura.

STEP 4 (riscrittura): ogni blocco di prosa viene riformulato con parole diverse ma
stesso significato, stessa struttura e lunghezza simile. Titoli, tabelle e didascalie
restano identici. Un controllo deterministico verifica che ogni valore protetto
(numeri, unità, codici, sigle, nomi di spie e comandi) sia rimasto identico e che gli
elenchi abbiano lo stesso numero di voci; se no, la pagina viene rifatta una volta
con l'elenco dei problemi, poi segnalata.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import llm
from .extraction import tokens

REVISION_VERSION = "1.0"
TIPI_BLOCCO = ["titolo", "paragrafo", "elenco", "avvertenza", "attenzione", "nota", "tabella", "didascalia"]
DA_RISCRIVERE = {"paragrafo", "elenco", "avvertenza", "attenzione", "nota"}
TIPI_PAGINA = ["contenuto", "indice", "copertina", "bianca", "altro"]
LINGUE = {"en": "English", "it": "Italian"}
Progress = Callable[[int, int], None]

# ---------------------------------------------------------------- valori protetti

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
_WORD_RE = re.compile(r"[#A-Za-z0-9][A-Za-z0-9()#/+\-.]*[A-Za-z0-9)#]|[A-Za-z0-9]")


def _pulisci(w: str) -> str:
    w = w.strip(".-/")
    if w.endswith(")") and "(" not in w:
        w = w[:-1]
    return w


def _parole_codice(text: str) -> set[str]:
    return {_pulisci(w) for w in _WORD_RE.findall(text)}


def numeri(text: str) -> set[str]:
    """Numeri normalizzati (1,250.5 e 1250.5 coincidono)."""
    return {re.sub(r"[.,]", "", n).lstrip("0") or "0" for n in _NUM_RE.findall(text)}


def protetti(text: str) -> set[str]:
    """Valori da conservare identici: numeri, codici alfanumerici e sigle in maiuscolo.

    Esempi: 28, 0.25, PW206, A109E, 109-0800-01, DC, GEN, BATT, EDU.
    """
    out: set[str] = set()
    for w in _WORD_RE.findall(text):
        w = _pulisci(w)
        if not w:
            continue
        has_digit = any(c.isdigit() for c in w)
        letters = [c for c in w if c.isalpha()]
        if has_digit and (letters or re.search(r"\d[-/]\d", w)):
            out.add(w)
        elif len(letters) >= 2 and all(c.isupper() for c in letters) and len(w) <= 12:
            out.add(w)
    return out


def mancanti(originale: str, riscritto: str) -> list[str]:
    """Valori protetti dell'originale che non compaiono nel testo riscritto."""
    words = _parole_codice(riscritto)
    miss = sorted(p for p in protetti(originale) if p not in words and p not in riscritto)
    miss += sorted(f"#{n}" for n in numeri(originale) - numeri(riscritto))
    return miss


# ---------------------------------------------------------------- intestazioni ripetute

def _norm_line(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(tokens(line)))


def righe_ripetute(testi: list[str], quota: float = 0.4) -> set[str]:
    """Righe presenti su molte pagine (intestazioni, piè di pagina, logo)."""
    count: Counter = Counter()
    for t in testi:
        count.update({_norm_line(l) for l in t.splitlines() if _norm_line(l)})
    soglia = max(3, int(quota * len(testi)))
    return {l for l, c in count.items() if c >= soglia}


def testo_riferimento(page: dict, ripetute: set[str]) -> tuple[str, str, str]:
    """Testo del sorgente per il confronto: nativo se c'è, altrimenti OCR.

    Restituisce (testo senza intestazioni ripetute, testo completo, canale).
    """
    nat, ocr = page.get("nativo") or {}, page.get("ocr") or {}
    if (nat.get("parole") or 0) >= 5:
        testo, canale = nat["testo"], "nativo"
    else:
        testo, canale = ocr.get("testo", ""), "ocr"
    righe = [l for l in testo.splitlines() if _norm_line(l) not in ripetute]
    return "\n".join(righe), testo, canale


# ---------------------------------------------------------------- STEP 3: trascrizione

SCHEMA_TRASCRIZIONE = {
    "type": "object",
    "properties": {
        "tipo_pagina": {"type": "string", "enum": TIPI_PAGINA},
        "blocchi": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": TIPI_BLOCCO},
                "testo": {"type": "string"},
                "celle": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                "concetti": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["tipo", "testo", "celle", "concetti"],
            "additionalProperties": False,
        }},
    },
    "required": ["tipo_pagina", "blocchi"],
    "additionalProperties": False,
}

SISTEMA_TRASCRIZIONE = """You transcribe one page of an aircraft maintenance training manual (EASA Part-66 / Part-147) into structured blocks. The page owner holds the rights to the document; the transcription is the reference for a faithful revision and for automatic completeness checks.

You receive the page image and the text extracted from the PDF (or by OCR). The image is the authority: use the extracted text to read small print, and correct OCR errors from the image. Never guess: if something is unreadable, transcribe what you can see and do not invent values.

Rules:
- Transcribe the printed content word for word, in reading order. Do not summarize, translate, correct or complete it.
- Leave out running headers and footers, logos, edition/revision marks and page numbers.
- Leave out labels and text that are part of a drawing, diagram, photo or cockpit/panel illustration; transcribe only the figure caption (block type "didascalia", e.g. "Figure 112 - ELECTRICAL POWER SYSTEM INDICATIONS").
- Block types: "titolo" for chapter/section/sub-section headings; "paragrafo" for running text; "elenco" for a bulleted or numbered list (one item per line, keep the original bullet or number); "avvertenza" for WARNING, "attenzione" for CAUTION, "nota" for NOTE (keep the WARNING/CAUTION/NOTE word at the start of the text); "tabella" for a table; "didascalia" for figure or table captions.
- For "tabella": put every cell in "celle" as rows of strings (header row first), exactly as printed; "testo" holds the table title if any, otherwise an empty string. For every other type "celle" is an empty array.
- "concetti": for each block, the key facts a student must learn from it, as short plain statements (what it is, what it does, how it works, limits, conditions, sequence of actions). Keep every value and name exactly as printed. Titles and captions have no concepts (empty array).
- "tipo_pagina": "indice" for a table of contents, list of figures or index page (return no blocks: it is regenerated automatically), "copertina" for a cover, "bianca" for an intentionally blank page (no blocks), "contenuto" for normal pages, "altro" otherwise."""


def _contenuto_trascrizione(img_jpeg: bytes, testo_estratto: str, canale: str) -> list[dict]:
    import base64
    return [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.standard_b64encode(img_jpeg).decode()}},
        {"type": "text", "text": (f"Text extracted from this page ({'PDF text layer' if canale == 'nativo' else 'OCR, may contain errors'}):\n"
                                  f"<extracted_text>\n{testo_estratto}\n</extracted_text>\n\nTranscribe the page.")},
    ]


def testo_blocco(b: dict) -> str:
    return "\n".join([b["testo"]] + [" | ".join(r) for r in b.get("celle") or []])


def riconcilia(trascr: dict, riferimento: str, canale: str, avvertenze_step1: Counter,
               completo: str | None = None) -> tuple[list[dict], dict]:
    """Confronto deterministico trascrizione ↔ testo estratto. Restituisce (flag, metriche).

    `riferimento` è senza intestazioni ripetute (per la copertura); `completo` è il testo
    intero della pagina (per cercare numeri e codici, che possono stare anche nelle intestazioni).
    """
    completo = completo if completo is not None else riferimento
    flags: list[dict] = []
    testo_tr = "\n".join(testo_blocco(b) for b in trascr["blocchi"])
    if trascr["tipo_pagina"] in ("indice", "bianca"):
        return flags, {"copertura": None}

    # 1) Valori nella trascrizione che il sorgente non contiene: possibile invenzione o
    #    lettura sbagliata (di uno dei due canali). Lo decide una persona guardando la pagina.
    num_extra = sorted(numeri(testo_tr) - numeri(completo))
    if num_extra:
        flags.append({"codice": "NUMERO_NON_NEL_SORGENTE", "gravita": "errore",
                      "messaggio": "Numeri nella trascrizione che il testo estratto non contiene",
                      "dettagli": {"numeri": num_extra[:30]}})
    ref_words = _parole_codice(completo)
    cod_extra = sorted(p for p in protetti(testo_tr) if any(c.isdigit() for c in p)
                       and p not in ref_words and p not in completo)
    if cod_extra:
        flags.append({"codice": "CODICE_NON_NEL_SORGENTE", "gravita": "avviso",
                      "messaggio": "Codici nella trascrizione scritti diversamente nel testo estratto",
                      "dettagli": {"codici": cod_extra[:30]}})

    # 2) Parole del sorgente assenti dalla trascrizione (le etichette dei disegni sono
    #    escluse di proposito, per questo la soglia non è 100%).
    tr_tokens = set(tokens(testo_tr))
    ref_tokens = [t for t in tokens(riferimento) if len(t) >= 3 and not t.isdigit()]
    copertura = (sum(1 for t in ref_tokens if t in tr_tokens) / len(ref_tokens)) if ref_tokens else 1.0
    if len(ref_tokens) >= 15 and copertura < 0.6:
        flags.append({"codice": "TRASCRIZIONE_INCOMPLETA", "gravita": "errore",
                      "messaggio": "Gran parte del testo della pagina non è nella trascrizione",
                      "dettagli": {"copertura": round(copertura, 3)}})
    elif len(ref_tokens) >= 15 and copertura < 0.85:
        flags.append({"codice": "COPERTURA_TRASCRIZIONE", "gravita": "avviso",
                      "messaggio": "Parte del testo della pagina non è nella trascrizione (spesso etichette di figure)",
                      "dettagli": {"copertura": round(copertura, 3)}})

    # 3) Avvertenze: confronto con quelle trovate dallo Step 1
    tr_av = Counter({"avvertenza": "WARNING", "attenzione": "CAUTION", "nota": "NOTE"}[b["tipo"]]
                    for b in trascr["blocchi"] if b["tipo"] in ("avvertenza", "attenzione", "nota"))
    if tr_av != avvertenze_step1 and (tr_av or avvertenze_step1):
        flags.append({"codice": "AVVERTENZE_DA_VERIFICARE", "gravita": "avviso",
                      "messaggio": "WARNING / CAUTION / NOTE diverse tra trascrizione ed estrazione",
                      "dettagli": {"trascrizione": dict(tr_av), "estrazione": dict(avvertenze_step1)}})
    return flags, {"copertura": round(copertura, 3), "canale": canale}


def trascrivi(step1: dict, step2: dict, immagini: dict[int, bytes], modello: str, effort: str,
              parallelo: int, progress: Progress) -> dict:
    """Esegue lo Step 3 su tutte le pagine. `immagini` contiene le pagine da trascrivere."""
    consumo = llm.Consumo()
    pagine_s1 = {p["pagina"]: p for p in step1["pagine"]}
    flag_s2 = {p["pagina"]: {f["codice"] for f in p["flag"]} for p in step2["pagine"]}
    ripetute = righe_ripetute([(p.get("ocr") or {}).get("testo", "") if (p.get("nativo") or {}).get("parole", 0) < 5
                               else p["nativo"]["testo"] for p in step1["pagine"]])
    risultati: dict[int, dict] = {}

    for n, p in pagine_s1.items():
        if n not in immagini:
            risultati[n] = {"pagina": n, "tipo_pagina": "bianca", "blocchi": [], "flag": [],
                            "metriche": {"copertura": None}, "saltata": True}

    def lavora(n: int) -> dict:
        page = pagine_s1[n]
        rif, completo, canale = testo_riferimento(page, ripetute)
        out = llm.chiama_json(modello=modello, sistema=SISTEMA_TRASCRIZIONE,
                              contenuto=_contenuto_trascrizione(immagini[n], completo, canale),
                              schema=SCHEMA_TRASCRIZIONE, consumo=consumo, effort=effort)
        av = Counter(w["tipo"] for w in ((page.get("nativo") if canale == "nativo" else page.get("ocr")) or {})
                     .get("avvertenze", []))
        flags, metriche = riconcilia(out, rif, canale, av, completo)
        blocchi = [{"id": f"p{n}-b{i + 1}", **b, "protetti": sorted(protetti(testo_blocco(b)))}
                   for i, b in enumerate(out["blocchi"])]
        return {"pagina": n, "tipo_pagina": out["tipo_pagina"], "blocchi": blocchi, "flag": flags,
                "metriche": metriche}

    da_fare = sorted(immagini)
    progress(0, len(da_fare))
    fatte = 0
    with ThreadPoolExecutor(max_workers=max(1, parallelo)) as ex:
        futures = {ex.submit(lavora, n): n for n in da_fare}
        for fut in as_completed(futures):
            n = futures[fut]
            try:
                risultati[n] = fut.result()
            except llm.LLMError as e:
                if e.fatale:
                    for f in futures:
                        f.cancel()
                    raise
                risultati[n] = {"pagina": n, "tipo_pagina": "altro", "blocchi": [], "metriche": {},
                                "flag": [{"codice": "ERRORE_AI", "gravita": "errore",
                                          "messaggio": "La trascrizione di questa pagina non è riuscita",
                                          "dettagli": {"errore": str(e)}}]}
            fatte += 1
            progress(fatte, len(da_fare))

    pagine = [risultati[n] for n in sorted(risultati)]
    tutti = [f for p in pagine for f in p["flag"]]
    by_sev = Counter(f["gravita"] for f in tutti)
    return {
        "versione": REVISION_VERSION,
        "modello": modello,
        "flag_step2_considerati": sorted({c for s in flag_s2.values() for c in s}),
        "secondo_passaggio": "non ancora attivo: arriva con il fact-check (MVP-3)",
        "esito": "verde" if by_sev["errore"] == 0 else "rosso",
        "riepilogo": {
            "pagine": len(pagine),
            "pagine_trascritte": len(da_fare),
            "blocchi": sum(len(p["blocchi"]) for p in pagine),
            "concetti": sum(len(b["concetti"]) for p in pagine for b in p["blocchi"]),
            "pagine_con_flag": sum(1 for p in pagine if p["flag"]),
            "flag_per_gravita": {k: by_sev.get(k, 0) for k in ("errore", "avviso", "info")},
            "flag_per_codice": dict(Counter(f["codice"] for f in tutti).most_common()),
            "per_tipo_pagina": dict(Counter(p["tipo_pagina"] for p in pagine)),
        },
        "consumo": consumo.as_dict(),
        "pagine": pagine,
    }


# ---------------------------------------------------------------- STEP 4: riscrittura

SCHEMA_RISCRITTURA = {
    "type": "object",
    "properties": {"blocchi": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "testo": {"type": "string"}},
        "required": ["id", "testo"], "additionalProperties": False}}},
    "required": ["blocchi"],
    "additionalProperties": False,
}


def sistema_riscrittura(lingua: str) -> str:
    return f"""You revise text blocks from an aircraft maintenance training manual (EASA Part-66 / Part-147). The owner of the manual holds the rights and wants the same manual reworded: the result must stay very close to the original and teach exactly the same things, with different wording.

Write in {LINGUE.get(lingua, 'English')}.

For each block you receive, return a reworded version with the same id:
- Same meaning, same technical content, same order of information, similar length (roughly 85-115% of the original). Do not summarize, do not expand, do not add explanations, examples or opinions, do not drop any detail.
- Change the wording moderately: synonyms for ordinary words, different sentence structure (clause order, active/passive), merge or split sentences where it reads naturally.
- Keep EXACTLY as written: every number, unit, value, limit, tolerance, part number, code, abbreviation and acronym; names of indicators, caution/warning lights, switches, panels, circuit breakers and messages (usually in capitals, e.g. "BATT HOT", "#1 DC GEN"); names of systems and components and other aviation technical terms (do not replace a technical term with a synonym); helicopter model names.
- Lists ("elenco"): same number of items, same order, same bullets or numbering, one item per line.
- WARNING / CAUTION / NOTE blocks: keep the WARNING/CAUTION/NOTE word at the start; keep every instruction, condition and consequence; reword only lightly.
- Return every block you received, once, with its id unchanged."""


def _parole(t: str) -> list[str]:
    return tokens(t)


def variazione(originale: str, riscritto: str) -> float:
    """Quota di testo cambiata (0 = identico, 1 = tutto diverso), sulle parole."""
    return round(1 - difflib.SequenceMatcher(None, _parole(originale), _parole(riscritto), autojunk=False).ratio(), 3)


def _voci(t: str) -> int:
    return sum(1 for l in t.splitlines() if l.strip())


def controlla_blocco(orig: dict, testo: str) -> list[str]:
    """Problemi di un blocco riscritto (vuoto = ok)."""
    problemi = []
    miss = mancanti(orig["testo"], testo)
    if miss:
        problemi.append("valori mancanti o modificati: " + ", ".join(m.lstrip("#") for m in miss[:15]))
    if orig["tipo"] == "elenco" and _voci(orig["testo"]) != _voci(testo):
        problemi.append(f"l'elenco ha {_voci(testo)} voci invece di {_voci(orig['testo'])}")
    lo, lr = len(_parole(orig["testo"])), len(_parole(testo))
    if lo >= 8 and not 0.6 <= lr / lo <= 1.6:
        problemi.append(f"lunghezza molto diversa ({lr} parole invece di {lo})")
    for kw in ("WARNING", "CAUTION", "NOTE"):
        if orig["testo"].lstrip().upper().startswith(kw) and not testo.lstrip().upper().startswith(kw):
            problemi.append(f"manca {kw} all'inizio")
    return problemi


def _messaggio_blocchi(blocchi: list[dict]) -> str:
    import json
    return json.dumps([{"id": b["id"], "tipo": b["tipo"], "testo": b["testo"]} for b in blocchi],
                      ensure_ascii=False, indent=1)


def riscrivi(step3: dict, lingua: str, modello: str, effort: str, parallelo: int,
             progress: Progress) -> dict:
    consumo = llm.Consumo()
    sistema = sistema_riscrittura(lingua)

    def lavora(page: dict) -> dict:
        da = [b for b in page["blocchi"] if b["tipo"] in DA_RISCRIVERE and b["testo"].strip()]
        nuovi: dict[str, str] = {}
        problemi: dict[str, list[str]] = {}
        tentativi = 0
        richiesta = da
        while richiesta and tentativi < 2:
            tentativi += 1
            testo = "Blocks to reword (JSON):\n" + _messaggio_blocchi(richiesta)
            if tentativi > 1:
                testo += "\n\nYour previous version of these blocks had problems; fix them:\n" + "\n".join(
                    f"- {i}: {'; '.join(p)}" for i, p in problemi.items())
            out = llm.chiama_json(modello=modello, sistema=sistema,
                                  contenuto=[{"type": "text", "text": testo}],
                                  schema=SCHEMA_RISCRITTURA, consumo=consumo, effort=effort)
            ricevuti = {b["id"]: b["testo"] for b in out["blocchi"]}
            problemi = {}
            for b in richiesta:
                t = ricevuti.get(b["id"])
                if t is None:
                    problemi[b["id"]] = ["blocco non restituito"]
                    continue
                p = controlla_blocco(b, t)
                nuovi[b["id"]] = t
                if p:
                    problemi[b["id"]] = p
            richiesta = [b for b in da if b["id"] in problemi]

        blocchi, flags = [], []
        for b in page["blocchi"]:
            if b["tipo"] in DA_RISCRIVERE and b["id"] in nuovi:
                t = nuovi[b["id"]]
                blocchi.append({**b, "testo_originale": b["testo"], "testo": t,
                                "variazione": variazione(b["testo"], t), "riscritto": True})
            else:
                blocchi.append({**b, "testo_originale": b["testo"], "variazione": 0.0, "riscritto": False})
        for bid, p in problemi.items():
            flags.append({"codice": "RISCRITTURA_NON_CONFORME", "gravita": "errore", "blocco": bid,
                          "messaggio": "Il blocco riscritto non rispetta i vincoli anche dopo il secondo tentativo",
                          "dettagli": {"problemi": p}})
        poco = [b["id"] for b in blocchi if b["riscritto"] and b["variazione"] < 0.1
                and len(_parole(b["testo_originale"])) >= 12]
        if poco:
            flags.append({"codice": "POCO_MODIFICATO", "gravita": "info",
                          "messaggio": "Blocchi quasi identici all'originale", "dettagli": {"blocchi": poco}})
        return {"pagina": page["pagina"], "tipo_pagina": page["tipo_pagina"], "blocchi": blocchi,
                "flag": flags, "tentativi": tentativi}

    pagine_in = step3["pagine"]
    risultati: dict[int, dict] = {}
    progress(0, len(pagine_in))
    fatte = 0
    with ThreadPoolExecutor(max_workers=max(1, parallelo)) as ex:
        futures = {ex.submit(lavora, p): p["pagina"] for p in pagine_in}
        for fut in as_completed(futures):
            n = futures[fut]
            try:
                risultati[n] = fut.result()
            except llm.LLMError as e:
                if e.fatale:
                    for f in futures:
                        f.cancel()
                    raise
                page = next(p for p in pagine_in if p["pagina"] == n)
                risultati[n] = {"pagina": n, "tipo_pagina": page["tipo_pagina"], "blocchi": [], "tentativi": 0,
                                "flag": [{"codice": "ERRORE_AI", "gravita": "errore",
                                          "messaggio": "La riscrittura di questa pagina non è riuscita",
                                          "dettagli": {"errore": str(e)}}]}
            fatte += 1
            progress(fatte, len(pagine_in))

    pagine = [risultati[n] for n in sorted(risultati)]
    tutti = [f for p in pagine for f in p["flag"]]
    by_sev = Counter(f["gravita"] for f in tutti)
    riscritti = [b for p in pagine for b in p["blocchi"] if b["riscritto"]]
    return {
        "versione": REVISION_VERSION,
        "modello": modello,
        "lingua": lingua,
        "esito": "verde" if by_sev["errore"] == 0 else "rosso",
        "riepilogo": {
            "pagine": len(pagine),
            "blocchi_riscritti": len(riscritti),
            "blocchi_invariati": sum(1 for p in pagine for b in p["blocchi"] if not b["riscritto"]),
            "variazione_media": round(sum(b["variazione"] for b in riscritti) / len(riscritti), 3) if riscritti else None,
            "pagine_rifatte": sum(1 for p in pagine if p["tentativi"] > 1),
            "flag_per_gravita": {k: by_sev.get(k, 0) for k in ("errore", "avviso", "info")},
            "flag_per_codice": dict(Counter(f["codice"] for f in tutti).most_common()),
        },
        "consumo": consumo.as_dict(),
        "pagine": pagine,
    }


# ---------------------------------------------------------------- stima dei costi

def pagine_da_trascrivere(step2: dict) -> list[int]:
    """Le pagine bianche o vuote non vanno al modello."""
    salta = {"PAGINA_VUOTA", "PAGINA_BIANCA_INTENZIONALE"}
    return [p["pagina"] for p in step2["pagine"] if not {f["codice"] for f in p["flag"]} & salta]


def stima_costo(step1: dict, step2: dict, modello_tr: str, modello_scr: str) -> dict:
    """Stima in dollari degli Step 3 e 4, prima di avviarli (intervallo ±)."""
    pagine = {p["pagina"]: p for p in step1["pagine"]}
    nums = pagine_da_trascrivere(step2)
    tr_in = tr_out = scr_in = scr_out = 0
    for n in nums:
        p = pagine[n]
        nat, ocr = p.get("nativo") or {}, p.get("ocr") or {}
        chars = nat.get("caratteri", 0) if nat.get("parole", 0) >= 5 else ocr.get("caratteri", 0)
        testo_tok = chars / 3.5
        w, h = p.get("dimensioni_pt", [612, 792])
        img_tok = (1568 * 1568 * min(w, h) / max(w, h)) / 750
        tr_in += img_tok + testo_tok + 400
        tr_out += testo_tok * 1.6 + 1200        # trascrizione + concetti + ragionamento
        scr_in += testo_tok * 0.8 + 300
        scr_out += testo_tok * 0.8 + 900        # testo riscritto + ragionamento
    def costo(m, i, o):
        pi, po = llm.PREZZI.get(m, llm.PREZZI["claude-opus-5-5"])
        return (i * pi + o * po) / 1e6
    c3, c4 = costo(modello_tr, tr_in, tr_out), costo(modello_scr, scr_in, scr_out * 1.15)  # 15% pagine rifatte
    tot = c3 + c4
    return {"pagine_ai": len(nums), "step3_usd": round(c3, 2), "step4_usd": round(c4, 2),
            "totale_usd": round(tot, 2), "minimo_usd": round(tot * 0.7, 2), "massimo_usd": round(tot * 1.6, 2),
            "modelli": {"step3": modello_tr, "step4": modello_scr}}
