import copy
import json
from pathlib import Path

from aerodoc.goldset import validate

EXAMPLE = json.loads((Path(__file__).resolve().parents[2] / "goldset" / "esempio.json").read_text())


def test_esempio_valido():
    assert validate(EXAMPLE) == []


def test_errori_rilevati():
    bad = copy.deepcopy(EXAMPLE)
    bad["concetti"].append(dict(bad["concetti"][0]))
    bad["concetti"][0]["pagine"] = [999]
    errs = validate(bad)
    assert any("duplicato" in e for e in errs) and any("fuori intervallo" in e for e in errs)
