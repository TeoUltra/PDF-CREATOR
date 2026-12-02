"""Scarica il manuale FAA (pubblico dominio) e ricava il campione di sviluppo da 300 pagine.

Uso (dalla cartella backend):  uv run python ../scripts/scarica_campione_faa.py ../samples
Crea: samples/campione_300.pdf  (pagine 41-340 del FAA-H-8083-31B, Airframe)
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

import pypdfium2 as pdfium

URL = ("https://www.faa.gov/regulations_policies/handbooks_manuals/aviation/"
       "FAA-H-8083-31B_Aviation_Maintenance_Technician_Handbook.pdf")
FIRST, LAST = 41, 340
EXPECTED_SHA256 = "eac343140aa36031df73988d564f50d5afb215860cb01f1fe367cc7a2b143812"


def main(out_dir: str) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    full = out / "FAA-H-8083-31B.pdf"
    if not full.exists():
        print("Download del manuale FAA (circa 110 MB)…")
        urllib.request.urlretrieve(URL, full)
    src = pdfium.PdfDocument(str(full))
    sample = pdfium.PdfDocument.new()
    sample.import_pages(src, list(range(FIRST - 1, LAST)))
    target = out / "campione_300.pdf"
    sample.save(str(target))
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"Creato {target} ({len(sample)} pagine), SHA-256 {digest}")
    if digest != EXPECTED_SHA256:
        print("Attenzione: SHA-256 diverso da quello del gold set (versione del PDF o di pypdfium2 diversa).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "samples"))
