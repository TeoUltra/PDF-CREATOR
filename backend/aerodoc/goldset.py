"""Validazione di un file gold set.  Uso: python -m aerodoc.goldset percorso.json"""
import json
import sys
from pathlib import Path

import jsonschema

SCHEMA = Path(__file__).resolve().parents[2] / "goldset" / "schema.json"


def validate(data: dict) -> list[str]:
    errors = [f"{'/'.join(map(str, e.path)) or '(radice)'}: {e.message}"
              for e in jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text())).iter_errors(data)]
    if errors:
        return errors
    doc = data["documento"]
    first, last = doc["intervallo_annotato"]
    if not 1 <= first <= last <= doc["pagine_totali"]:
        errors.append("documento/intervallo_annotato: fuori dal numero di pagine")
    in_range = lambda p: first <= p <= last  # noqa: E731
    seen = set()
    for pg in data["pagine"]:
        if not in_range(pg["pagina"]):
            errors.append(f"pagine: pagina {pg['pagina']} fuori dall'intervallo annotato")
        if pg["pagina"] in seen:
            errors.append(f"pagine: pagina {pg['pagina']} duplicata")
        seen.add(pg["pagina"])
    ids = [c["id"] for c in data["concetti"]]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"concetti: id {dup} duplicato")
    for c in data["concetti"]:
        errors += [f"concetti/{c['id']}: pagina {p} fuori intervallo" for p in c["pagine"] if not in_range(p)]
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    errors = validate(json.loads(Path(argv[0]).read_text()))
    for e in errors:
        print("ERRORE", e)
    print("Gold set valido" if not errors else f"{len(errors)} errori")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
