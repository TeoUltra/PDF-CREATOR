"""Implementazione degli step eseguiti dal worker.

Ogni step legge gli artefatti degli step precedenti dall'archivio cifrato e ne
scrive di nuovi (JSON). Nel database restano solo l'hash del report e un riepilogo.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import completeness, extraction, pipeline, revision
from .config import get_settings
from .models import Document, Project, StepRun
from .storage import BlobStore

Progress = Callable[[int, int], None]
IMPLEMENTED = {1, 2, 3, 4}
# Step disponibili per modalità in questa versione (MVP-2: AI solo in Modalità A).
_PER_MODALITA = {"A": {1, 2, 3, 4}, "B": {1, 2}}


def implemented(mode: str) -> set[int]:
    return _PER_MODALITA.get(mode, set())


def license_document(session: Session, project: Project) -> Document | None:
    return session.execute(select(Document).where(
        Document.project_id == project.id, Document.role == "license",
        Document.deleted_at.is_(None))).scalar_one_or_none()


def source_document(session: Session, project: Project) -> Document:
    doc = session.execute(select(Document).where(
        Document.project_id == project.id, Document.role == "source",
        Document.deleted_at.is_(None))).scalar_one_or_none()
    if doc is None:
        raise pipeline.PipelineError("Il progetto non ha un documento sorgente")
    return doc


def report_of(session: Session, project: Project, step: int) -> StepRun:
    """Ultimo report valido (verde o accettato) di uno step precedente."""
    state = next(s for s in pipeline.status(session, project) if s.step.number == step)
    if state.status not in pipeline.OK_STATUSES or not state.run or not state.run.report_sha256:
        raise pipeline.PipelineError(f"Manca un report valido dello Step {step}")
    return state.run


def _json(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def run_step1(session: Session, project: Project, store: BlobStore, progress: Progress):
    doc = source_document(session, project)
    t0 = time.monotonic()
    result = extraction.extract(store.get(doc.sha256), language=project.source_language,
                                workers=get_settings().ocr_workers or None, progress=progress)
    result["documento_sha256"] = doc.sha256
    digest = store.put(_json(result))
    summary = {
        "pagine": result["pagine_pdfium"],
        "pagine_estratte": result["pagine_estratte"],
        "pagine_con_errori": sum(1 for p in result["pagine"] if p["errori"]),
        "parole_nativo": sum((p["nativo"] or {}).get("parole", 0) for p in result["pagine"]),
        "parole_ocr": sum((p["ocr"] or {}).get("parole", 0) for p in result["pagine"]),
        "durata_s": round(time.monotonic() - t0),
        "versione": result["versione_estrattore"],
    }
    # Lo Step 1 è verde se tutte le pagine sono state processate; i problemi
    # di contenuto vengono valutati e segnalati dallo Step 2.
    passed = result["pagine_estratte"] == result["pagine_pdfium"]
    return passed, summary, digest


def run_step2(session: Session, project: Project, store: BlobStore, progress: Progress):
    s1 = report_of(session, project, 1)
    progress(0, 1)
    report = completeness.check(json.loads(store.get(s1.report_sha256)))
    report["step1_report_sha256"] = s1.report_sha256
    digest = store.put(_json(report))
    progress(1, 1)
    summary = {"esito": report["esito"], **report["riepilogo"]}
    return report["esito"] == "verde", summary, digest


def _load(store: BlobStore, run: StepRun) -> dict:
    return json.loads(store.get(run.report_sha256))


def cost_estimate(session: Session, project: Project, store: BlobStore) -> dict | None:
    """Stima dei costi AI (Step 3-4), disponibile appena lo Step 2 ha un report valido."""
    try:
        s1, s2 = report_of(session, project, 1), report_of(session, project, 2)
    except (pipeline.PipelineError, StopIteration):
        return None
    st = get_settings()
    return revision.stima_costo(_load(store, s1), _load(store, s2),
                                st.ai_modello_trascrizione, st.ai_modello_scrittura)


def run_step3(session: Session, project: Project, store: BlobStore, progress: Progress):
    if project.mode != "A":
        raise pipeline.PipelineError("Lo Step 3 della Modalità B arriva nelle prossime fasi")
    st = get_settings()
    s1, s2 = report_of(session, project, 1), report_of(session, project, 2)
    step1, step2 = _load(store, s1), _load(store, s2)
    doc = source_document(session, project)
    t0 = time.monotonic()
    immagini = extraction.render_for_ai(store.get(doc.sha256), revision.pagine_da_trascrivere(step2))
    report = revision.trascrivi(step1, step2, immagini, st.ai_modello_trascrizione, st.ai_effort,
                                st.ai_parallelo, progress)
    report["step1_report_sha256"], report["step2_report_sha256"] = s1.report_sha256, s2.report_sha256
    digest = store.put(_json(report))
    summary = {"esito": report["esito"], **report["riepilogo"], "costo_usd": report["consumo"]["costo_usd"],
               "durata_s": round(time.monotonic() - t0)}
    return report["esito"] == "verde", summary, digest


def run_step4(session: Session, project: Project, store: BlobStore, progress: Progress):
    if project.mode != "A":
        raise pipeline.PipelineError("Lo Step 4 della Modalità B arriva nelle prossime fasi")
    st = get_settings()
    s3 = report_of(session, project, 3)
    t0 = time.monotonic()
    report = revision.riscrivi(_load(store, s3), project.target_language, st.ai_modello_scrittura,
                               st.ai_effort, st.ai_parallelo, progress)
    report["step3_report_sha256"] = s3.report_sha256
    digest = store.put(_json(report))
    summary = {"esito": report["esito"], **report["riepilogo"], "costo_usd": report["consumo"]["costo_usd"],
               "durata_s": round(time.monotonic() - t0)}
    return report["esito"] == "verde", summary, digest


HANDLERS = {1: run_step1, 2: run_step2, 3: run_step3, 4: run_step4}
