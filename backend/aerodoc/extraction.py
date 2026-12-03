"""STEP 1 – Estrazione deterministica, con due canali indipendenti.

Canale NATIVO  (struttura del PDF)
  - testo, parole, tabelle, immagini, didascalie, avvertenze: pdfplumber (pdfminer)
  - conteggio pagine e oggetti immagine: pypdfium2 (motore PDFium, indipendente da pdfminer)
Canale OCR     (pixel della pagina renderizzata)
  - rendering a 300 dpi con PDFium, testo e confidenza con Tesseract
  - tabelle rilevate dalle linee di griglia nell'immagine (OpenCV)
  - didascalie e avvertenze cercate nel testo OCR

Ogni elemento viene così misurato da due sorgenti diverse e lo Step 2 le confronta.
Nessuna AI: a parità di file e versioni delle librerie il risultato è identico.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager

import cv2
import numpy as np
import pdfplumber
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytesseract

# Tesseract usa OpenMP: con più processi in parallelo i thread si contendono la CPU
# e i tempi esplodono (minuti per pagina). Un thread per processo, parallelismo sui processi.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

EXTRACTOR_VERSION = "1.0"
OCR_DPI = 300
OCR_LANGS = {"en": "eng", "it": "ita"}

# Avvertenze: parola chiave all'inizio di una riga, eventualmente seguita da ":" o "."
_WARN_RE = re.compile(
    r"^\s*(WARNING|CAUTION|NOTE|AVVERTENZA|ATTENZIONE|NOTA)\b\s*[:.\-–]?\s*(.*)$", re.M)
_WARN_MAP = {"AVVERTENZA": "WARNING", "ATTENZIONE": "CAUTION", "NOTA": "NOTE"}
# Didascalie: "Figure 12-3." / "Fig. 4" / "Table 2-1" / "Figura" / "Tabella"
_CAPTION_RE = re.compile(
    r"^\s*(Figure|Fig\.|Table|Figura|Tabella)\s+([A-Z]?\d+(?:[-.]\d+)*)\.?\s*(.*)$", re.M)
# Numero di pagina stampato: "12-34", "A-3", "34"
_PAGE_LABEL_RE = re.compile(r"^(?:[A-Z]|\d{1,2})-\d{1,3}$|^\d{1,4}$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    """Normalizzazione comune ai due canali, per confrontare parole e non formattazione."""
    return _TOKEN_RE.findall(text.lower().replace("ﬁ", "fi").replace("ﬂ", "fl"))


def find_warnings(text: str) -> list[dict]:
    out = []
    for m in _WARN_RE.finditer(text):
        kind = m.group(1).upper()
        out.append({"tipo": _WARN_MAP.get(kind, kind), "testo": m.group(2).strip()[:200]})
    return out


def find_captions(text: str) -> list[dict]:
    return [{"tipo": m.group(1).rstrip(".").lower(), "numero": m.group(2),
             "testo": m.group(3).strip()[:200]} for m in _CAPTION_RE.finditer(text)]


def find_page_label(lines: list[str]) -> str | None:
    """Cerca il numero di pagina stampato nelle prime/ultime righe."""
    candidates = [ln.strip() for ln in lines[-3:][::-1] + lines[:2] if ln.strip()]
    for ln in candidates:
        for piece in (ln, ln.split()[-1] if ln.split() else "", ln.split()[0] if ln.split() else ""):
            if _PAGE_LABEL_RE.match(piece):
                return piece
    return None


# ---------------------------------------------------------------- canale nativo

def _native_page(plumber_page, pdfium_page) -> dict:
    # Testo in ordine di lettura da PDFium: rispetta le colonne (pdfplumber unisce le
    # righe di colonne diverse e in alcuni casi perde interi paragrafi).
    textpage = pdfium_page.get_textpage()
    text = textpage.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
    n_chars = textpage.count_chars()
    textpage.close()
    plumber_text = plumber_page.extract_text() or ""
    tables = []
    for t in plumber_page.find_tables():
        rows = t.extract()
        tables.append({"bbox": [round(v, 1) for v in t.bbox], "righe": len(rows),
                       "colonne": max((len(r) for r in rows), default=0),
                       "celle": [[(c or "").strip() for c in r] for r in rows]})
    images = [{"bbox": [round(im["x0"], 1), round(im["top"], 1), round(im["x1"], 1), round(im["bottom"], 1)],
               "pixel": list(im.get("srcsize") or [])}
              for im in plumber_page.images]
    pdfium_images = sum(1 for _ in pdfium_page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=3))
    return {
        "testo": text,
        "parole": len(text.split()),
        "caratteri": n_chars,
        # Secondo motore nativo, usato per verificare che i due parser concordino.
        "testo_pdfplumber": plumber_text,
        "parole_pdfplumber": len(plumber_text.split()),
        "tabelle": tables,
        "immagini": images,
        "immagini_pdfium": pdfium_images,
        "didascalie": find_captions(text),
        "avvertenze": find_warnings(text),
        "numero_stampato": find_page_label(text.splitlines()),
    }


# ---------------------------------------------------------------- canale OCR

def _detect_grid_tables(gray: np.ndarray) -> tuple[list[list[int]], np.ndarray]:
    """Tabelle come regioni con griglia di linee orizzontali e verticali.
    Restituisce i riquadri e la maschera delle linee (per cancellarle prima dell'OCR)."""
    bw = cv2.adaptiveThreshold(~gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)
    h, w = bw.shape
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(w // 30, 10), 1)))
    vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(h // 60, 10))))
    grid = cv2.dilate(cv2.add(horiz, vert), np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    tables = []
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        if cw < w * 0.15 or ch < h * 0.03:
            continue
        roi_h, roi_v = horiz[y:y + ch, x:x + cw], vert[y:y + ch, x:x + cw]
        # Una tabella ha righe che attraversano tutta la larghezza e colonne che
        # attraversano quasi tutta l'altezza; gli schemi a riquadri no.
        h_segs = [cv2.boundingRect(c2) for c2 in cv2.findContours(roi_h, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]]
        v_segs = [cv2.boundingRect(c2) for c2 in cv2.findContours(roi_v, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]]
        full_h = sum(1 for (_, _, sw, _) in h_segs if sw >= 0.9 * cw)
        full_v = sum(1 for (_, _, _, sh) in v_segs if sh >= 0.6 * ch)
        if full_h >= 3 and full_v >= 2:
            rows_y = sorted(sy + sh / 2 + y for (_, sy, sw, sh) in h_segs if sw >= 0.9 * cw)
            tables.append([x, y, x + cw, y + ch, rows_y])
    return tables, cv2.add(horiz, vert)


def _ocr_words(img, lang: str, psm: int, scale: float, dx: int = 0, dy: int = 0):
    data = pytesseract.image_to_data(img, lang=lang, config=f"--psm {psm}",
                                     output_type=pytesseract.Output.DICT)
    words, lines, cur_key, cur = [], [], None, []
    for i, txt in enumerate(data["text"]):
        txt = (txt or "").strip()
        conf = float(data["conf"][i])
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if key != cur_key and cur:
            lines.append(" ".join(cur)); cur = []
        cur_key = key
        if not txt or conf < 0:
            continue
        cur.append(txt)
        x, y = (data["left"][i] + dx) / scale, (data["top"][i] + dy) / scale
        w, h = data["width"][i] / scale, data["height"][i] / scale
        words.append([txt, round(x, 1), round(y, 1), round(x + w, 1), round(y + h, 1), round(conf)])
    if cur:
        lines.append(" ".join(cur))
    return words, lines


def _ocr_page(pdfium_page, lang: str) -> dict:
    scale = OCR_DPI / 72
    pil = pdfium_page.render(scale=scale, grayscale=True).to_pil()
    gray = np.array(pil)
    words, lines = _ocr_words(pil, lang, 3, scale)
    grids, line_mask = _detect_grid_tables(gray)
    # Tesseract salta il testo dentro le griglie: ogni tabella viene riletta da sola,
    # dopo aver cancellato le linee, come blocco di testo uniforme (psm 6).
    for x0, y0, x1, y1, _ in grids:
        box_pt = [x0 / scale, y0 / scale, x1 / scale, y1 / scale]
        words = [w for w in words if not _center_in(w, box_pt)]
        crop = gray[y0:y1, x0:x1].copy()
        crop[cv2.dilate(line_mask[y0:y1, x0:x1], np.ones((3, 3), np.uint8)) > 0] = 255
        t_words, t_lines = _ocr_words(crop, lang, 6, scale, x0, y0)
        words += t_words
        lines += t_lines
    confs = [w[5] for w in words]
    text = "\n".join(lines)
    return {
        "testo": text,
        "parole": len(words),
        "caratteri": sum(len(w[0]) for w in words),
        "confidenza_media": round(float(np.mean(confs)), 1) if confs else None,
        "parole_bbox": words,
        "tabelle": [{"bbox": [round(v / scale, 1) for v in g[:4]],
                     "righe_y": [round(v / scale, 1) for v in g[4]]} for g in grids],
        "didascalie": find_captions(text),
        "avvertenze": find_warnings(text),
        "numero_stampato": find_page_label(lines),
    }


def _center_in(w: list, box: list) -> bool:
    cx, cy = (w[1] + w[3]) / 2, (w[2] + w[4]) / 2
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3]


# ---------------------------------------------------------------- orchestrazione

def _extract_page(pdf_path: str, index: int, lang: str) -> dict:
    """Estrae una pagina con entrambi i canali. Eseguita in un processo separato."""
    page_no = index + 1
    result: dict = {"pagina": page_no, "errori": []}
    doc = pdfium.PdfDocument(pdf_path)
    try:
        pp = doc[index]
        w, h = pp.get_size()
        result["dimensioni_pt"] = [round(w, 1), round(h, 1)]
        try:
            with pdfplumber.open(pdf_path, pages=[page_no]) as pl:
                result["nativo"] = _native_page(pl.pages[0], pp)
        except Exception as e:  # noqa: BLE001 – l'errore diventa un flag nello Step 2
            result["nativo"] = None
            result["errori"].append(f"nativo: {type(e).__name__}: {e}")
        try:
            result["ocr"] = _ocr_page(pp, lang)
        except Exception as e:  # noqa: BLE001
            result["ocr"] = None
            result["errori"].append(f"ocr: {type(e).__name__}: {e}")
    finally:
        doc.close()
    return result


@contextmanager
def _private_tempfile(data: bytes):
    """Il PDF decifrato vive solo in un file temporaneo privato, cancellato subito dopo."""
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        yield path
    finally:
        if os.path.exists(path):
            with open(path, "r+b") as f:
                f.write(b"\0" * os.path.getsize(path))
            os.unlink(path)


def extract(pdf_bytes: bytes, language: str = "en", workers: int | None = None,
            progress: Callable[[int, int], None] | None = None,
            pages: list[int] | None = None) -> dict:
    """Estrae tutto il documento. `pages` (1-based) limita l'estrazione, utile per i test."""
    lang = OCR_LANGS.get(language, "eng")
    with _private_tempfile(pdf_bytes) as path:
        doc = pdfium.PdfDocument(path)
        n_pdfium = len(doc)
        doc.close()
        with pdfplumber.open(path) as pl:
            n_plumber = len(pl.pages)
        targets = [p - 1 for p in pages] if pages else list(range(n_pdfium))
        results: dict[int, dict] = {}
        workers = workers or max(1, min(os.cpu_count() or 1, 8))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_extract_page, path, i, lang): i for i in targets}
            for done, fut in enumerate(as_completed(futures), 1):
                i = futures[fut]
                try:
                    results[i] = fut.result()
                except Exception as e:  # noqa: BLE001
                    results[i] = {"pagina": i + 1, "nativo": None, "ocr": None,
                                  "errori": [f"pagina: {type(e).__name__}: {e}"]}
                if progress:
                    progress(done, len(targets))
    return {
        "versione_estrattore": EXTRACTOR_VERSION,
        "librerie": {"pdfplumber": pdfplumber.__version__, "pypdfium2": pdfium.PYPDFIUM_INFO.api_tag
                     if hasattr(pdfium, "PYPDFIUM_INFO") else "?",
                     "tesseract": str(pytesseract.get_tesseract_version()), "opencv": cv2.__version__},
        "ocr": {"dpi": OCR_DPI, "lingua": lang},
        "pagine_pdfium": n_pdfium,
        "pagine_pdfplumber": n_plumber,
        "pagine_estratte": len(results),
        "pagine": [results[i] for i in sorted(results)],
    }


def render_png(pdf_bytes: bytes, page_no: int, dpi: int = 110) -> bytes:
    """Anteprima di una pagina per la vista di controllo."""
    doc = pdfium.PdfDocument(io.BytesIO(pdf_bytes))
    try:
        if not 1 <= page_no <= len(doc):
            raise IndexError("Pagina inesistente")
        img = doc[page_no - 1].render(scale=dpi / 72).to_pil()
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    finally:
        doc.close()


def render_for_ai(pdf_bytes: bytes, page_numbers: list[int], long_side_px: int = 1568) -> dict[int, bytes]:
    """Immagini JPEG delle pagine per i modelli AI (lato lungo ~1568 px, il massimo utile).

    PDFium non è thread-safe: si rende tutto qui, in sequenza, prima delle chiamate parallele.
    """
    out: dict[int, bytes] = {}
    doc = pdfium.PdfDocument(io.BytesIO(pdf_bytes))
    try:
        for n in page_numbers:
            page = doc[n - 1]
            w, h = page.get_size()
            img = page.render(scale=long_side_px / max(w, h)).to_pil().convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            out[n] = buf.getvalue()
    finally:
        doc.close()
    return out
