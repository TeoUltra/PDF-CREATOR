"""Misura degli Step 1-2 contro un gold set annotato a mano.

Uso: python -m aerodoc.evaluate goldset.json step1.json step2.json

Per ogni elemento annotato (frase, tabella, avvertenza, figura) l'esito è:
  estratto            -> presente nell'estrazione nativa
  mancante_segnalato  -> assente, ma lo Step 2 ha un flag pertinente sulla pagina
  mancante_senza_flag -> assente e nessun flag: è la metrica che deve restare a ZERO
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from .completeness import _mentions, real_tables
from .extraction import tokens

FLAG_TESTO = {"BLOCCO_MANCANTE", "SOLO_OCR", "ILLEGGIBILE", "TESTO_IN_IMMAGINE", "COPERTURA_BASSA",
              "PARSER_NATIVI_DIVERSI", "ERRORE_ESTRAZIONE"}
FLAG_TABELLE = {"TABELLA_SOLO_OCR", "TABELLA_SOLO_NATIVO", "ERRORE_ESTRAZIONE"}
FLAG_AVVERTENZE = {"AVVERTENZE_DIVERSE", "ERRORE_ESTRAZIONE"} | FLAG_TESTO
FLAG_FIGURE = {"DIDASCALIE_DIVERSE", "ERRORE_ESTRAZIONE"} | FLAG_TESTO


def _contains(text: str, sentence: str) -> bool:
    hay = " " + " ".join(tokens(text)) + " "
    return " " + " ".join(tokens(sentence)) + " " in hay


def _outcome(found: bool, page_flags: set[str], relevant: set[str]) -> str:
    if found:
        return "estratto"
    return "mancante_segnalato" if page_flags & relevant else "mancante_senza_flag"


def evaluate(gold: dict, step1: dict, step2: dict) -> dict:
    ex = {p["pagina"]: p for p in step1["pagine"]}
    rep = {p["pagina"]: p for p in step2["pagine"]}
    items: list[dict] = []
    for g in gold["pagine"]:
        n = g["pagina"]
        nat = (ex.get(n) or {}).get("nativo") or {"testo": "", "tabelle": [], "avvertenze": []}
        flags = {f["codice"] for f in (rep.get(n) or {}).get("flag", [])}

        for s in g["frasi_campione"]:
            items.append({"tipo": "frase", "pagina": n, "elemento": s[:80],
                          "esito": _outcome(_contains(nat["testo"], s), flags, FLAG_TESTO)})
        found_tables = len(real_tables(nat["tabelle"]))
        for i in range(g["tabelle"]):
            items.append({"tipo": "tabella", "pagina": n, "elemento": f"tabella {i + 1}",
                          "esito": _outcome(i < found_tables, flags, FLAG_TABELLE)})
        have = Counter(w["tipo"] for w in nat["avvertenze"])
        for w in g["avvertenze"]:
            ok = have[w["tipo"]] > 0
            have[w["tipo"]] -= 1
            items.append({"tipo": "avvertenza", "pagina": n, "elemento": f"{w['tipo']}: {w['inizio']}",
                          "esito": _outcome(ok, flags, FLAG_AVVERTENZE)})
        for f in g["figure"]:
            items.append({"tipo": "figura", "pagina": n, "elemento": f"Figure {f}",
                          "esito": _outcome(_mentions(nat["testo"], f), flags, FLAG_FIGURE)})
        if g.get("testo_solo_in_immagine"):
            items.append({"tipo": "testo_in_immagine", "pagina": n, "elemento": "testo solo in immagine",
                          "esito": "mancante_segnalato" if flags & FLAG_TESTO else "mancante_senza_flag"})

    by_type: dict[str, Counter] = {}
    for it in items:
        by_type.setdefault(it["tipo"], Counter())[it["esito"]] += 1
    tables_extra = sum(max(0, len(real_tables(((ex.get(g["pagina"]) or {}).get("nativo") or {}).get("tabelle", [])))
                           - g["tabelle"]) for g in gold["pagine"])
    total = Counter(it["esito"] for it in items)
    return {
        "pagine_valutate": len(gold["pagine"]),
        "elementi": len(items),
        "mancanti_senza_flag": total["mancante_senza_flag"],
        "estratti_pct": round(100 * total["estratto"] / len(items), 1) if items else None,
        "per_tipo": {k: dict(v) for k, v in by_type.items()},
        "tabelle_in_eccesso_nativo": tables_extra,
        "dettaglio_problemi": [it for it in items if it["esito"] != "estratto"],
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    gold, s1, s2 = (json.loads(Path(a).read_text()) for a in argv)
    r = evaluate(gold, s1, s2)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 1 if r["mancanti_senza_flag"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
