"""API HTTP. Messaggi all'utente in italiano.

MVP a utente singolo: l'utente è indicato dall'header X-Utente. L'autenticazione
con ruoli (admin, autore, revisore) arriva in Fase 2.
"""
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

import json

from fastapi.responses import Response

from . import audit, pipeline, steps
from .config import get_settings
from .db import get_session
from .models import AuditEntry, Document, Job, Project
from .storage import BlobStore
from .worker import enqueue

app = FastAPI(title="AeroDoc", version="0.0.1")
MAX_PDF_BYTES = 200 * 1024 * 1024


def actor(x_utente: str = Header(default="utente-locale")) -> str:
    return x_utente.strip()[:200] or "utente-locale"


def blobstore() -> BlobStore:
    s = get_settings()
    return BlobStore(s.storage_dir, s.master_key)


def _project(session: Session, project_id: uuid.UUID) -> Project:
    p = session.get(Project, project_id)
    if p is None:
        raise HTTPException(404, "Progetto non trovato")
    return p


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    mode: str = Field(pattern="^[AB]$", description="A = documento con diritti, B = documento di terzi")
    source_language: str = "en"
    target_language: str = "en"
    processing: str = Field(default="cloud", pattern="^(cloud|local)$")


@app.get("/api/salute")
def health():
    return {"stato": "ok"}


@app.post("/api/progetti", status_code=201)
def create_project(body: ProjectIn, session: Session = Depends(get_session),
                   who: str = Depends(actor)):
    return _project_out(create(session, body, who))


def create(session: Session, body: ProjectIn, who: str) -> Project:
    if body.mode not in get_settings().enabled_modes:
        raise HTTPException(422, f"La Modalità {body.mode} non è disponibile in questa versione")
    p = Project(name=body.name, mode=body.mode, source_language=body.source_language,
                target_language=body.target_language, processing=body.processing, created_by=who)
    session.add(p)
    session.flush()
    audit.append(session, who, "project.create",
                 {"mode": p.mode, "processing": p.processing,
                  "lang": [p.source_language, p.target_language]}, project_id=p.id)
    session.commit()
    return p


@app.get("/api/progetti")
def list_projects(session: Session = Depends(get_session)):
    return [_project_out(p) for p in session.execute(
        select(Project).order_by(Project.created_at.desc())).scalars()]


@app.post("/api/progetti/{project_id}/sorgente", status_code=201)
async def upload_source(project_id: uuid.UUID, file: UploadFile,
                        session: Session = Depends(get_session), who: str = Depends(actor),
                        store: BlobStore = Depends(blobstore)):
    data = await file.read(MAX_PDF_BYTES + 1)
    doc = save_source(session, _project(session, project_id), data, file.filename, who, store)
    return {"id": str(doc.id), "sha256": doc.sha256, "dimensione": doc.size_bytes}


def save_source(session: Session, p: Project, data: bytes, filename: str | None, who: str,
                store: BlobStore) -> Document:
    existing = session.execute(select(Document).where(
        Document.project_id == p.id, Document.role == "source",
        Document.deleted_at.is_(None))).first()
    if existing:
        raise HTTPException(409, "Il progetto ha già un documento sorgente")
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "File troppo grande (massimo 200 MB)")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Il file non è un PDF")
    digest = store.put(data)
    doc = Document(project_id=p.id, role="source", filename=(filename or "sorgente.pdf")[:500],
                   sha256=digest, size_bytes=len(data))
    session.add(doc)
    session.flush()
    audit.append(session, who, "document.upload",
                 {"document_id": str(doc.id), "role": "source", "sha256": digest,
                  "size_bytes": len(data)}, project_id=p.id)
    session.commit()
    return doc


LICENSE_TYPES = {b"%PDF-": "application/pdf", b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}
DICHIARAZIONE = ("Dichiaro di essere titolare dei diritti sul documento sorgente, o di avere una "
                 "licenza che ne consente revisione, riformattazione, traduzione e rebranding.")


@app.post("/api/progetti/{project_id}/licenza", status_code=201)
async def upload_license(project_id: uuid.UUID, file: UploadFile, dichiaro: bool = False,
                         session: Session = Depends(get_session), who: str = Depends(actor),
                         store: BlobStore = Depends(blobstore)):
    data = await file.read(MAX_PDF_BYTES + 1)
    doc = save_license(session, _project(session, project_id), data, file.filename, dichiaro, who, store)
    return {"id": str(doc.id), "sha256": doc.sha256}


def save_license(session: Session, p: Project, data: bytes, filename: str | None, declared: bool,
                 who: str, store: BlobStore) -> Document:
    if p.mode != "A":
        raise HTTPException(409, "La licenza si carica solo nei progetti in Modalità A")
    if not declared:
        raise HTTPException(422, "Serve la dichiarazione di titolarità dei diritti")
    if steps.license_document(session, p) is not None:
        raise HTTPException(409, "Il progetto ha già una licenza")
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "File troppo grande (massimo 200 MB)")
    if not any(data.startswith(m) for m in LICENSE_TYPES):
        raise HTTPException(415, "La licenza deve essere un PDF o un'immagine (PNG, JPG)")
    digest = store.put(data)
    doc = Document(project_id=p.id, role="license", filename=(filename or "licenza")[:500],
                   sha256=digest, size_bytes=len(data))
    session.add(doc)
    session.flush()
    audit.append(session, who, "license.declare",
                 {"document_id": str(doc.id), "sha256": digest, "size_bytes": len(data),
                  "dichiarazione": DICHIARAZIONE}, project_id=p.id)
    session.commit()
    return doc


@app.get("/api/progetti/{project_id}/stima-costi")
def api_cost_estimate(project_id: uuid.UUID, session: Session = Depends(get_session),
                      store: BlobStore = Depends(blobstore)):
    est = steps.cost_estimate(session, _project(session, project_id), store)
    if est is None:
        raise HTTPException(409, "La stima è disponibile dopo lo Step 2")
    return est


@app.get("/api/progetti/{project_id}/pipeline")
def pipeline_status(project_id: uuid.UUID, session: Session = Depends(get_session)):
    p = _project(session, project_id)
    return [{
        "step": s.step.number, "codice": s.step.code, "nome": s.step.name, "tipo": s.step.kind,
        "stato": s.status, "tentativo": s.run.attempt if s.run else None,
        "nota_accettazione": s.run.override_note if s.run else None,
        "riepilogo": s.run.summary if s.run else None,
        "avanzamento": _progress(session, s.run),
    } for s in pipeline.status(session, p)]


def _progress(session: Session, run) -> dict | None:
    if run is None or run.status != "running":
        return None
    job = session.execute(select(Job).where(Job.step_run_id == run.id)).scalar_one_or_none()
    if job is None:
        return None
    return {"stato": job.status, "fatti": job.progress_done, "totale": job.progress_total}


class AcceptIn(BaseModel):
    nota: str


def start_and_enqueue(session: Session, project: Project, step: int, who: str):
    if step not in steps.implemented(project.mode):
        raise HTTPException(409, f"Lo Step {step} non è ancora disponibile in questa versione")
    try:
        if step == 1:
            steps.source_document(session, project)
            if project.mode == "A" and steps.license_document(session, project) is None:
                raise pipeline.PipelineError("Modalità A: manca la licenza o la dichiarazione dei diritti")
        run = pipeline.start_step(session, project, step, who)
    except pipeline.PipelineError as e:
        raise HTTPException(409, str(e)) from e
    enqueue(session, run)
    session.commit()
    return run


def accept(session: Session, project: Project, step: int, who: str, note: str):
    state = next((s for s in pipeline.status(session, project) if s.step.number == step), None)
    if state is None or state.run is None:
        raise HTTPException(404, "Step non trovato")
    try:
        pipeline.accept_step(session, state.run, who, note)
    except pipeline.PipelineError as e:
        raise HTTPException(409, str(e)) from e
    session.commit()


def load_report(session: Session, project: Project, step: int, store: BlobStore) -> dict:
    state = next((s for s in pipeline.status(session, project) if s.step.number == step), None)
    if state is None or state.run is None or not state.run.report_sha256:
        raise HTTPException(404, "Report non disponibile")
    return json.loads(store.get(state.run.report_sha256))


@app.post("/api/progetti/{project_id}/step/{step}/avvia", status_code=202)
def api_start(project_id: uuid.UUID, step: int, session: Session = Depends(get_session),
              who: str = Depends(actor)):
    run = start_and_enqueue(session, _project(session, project_id), step, who)
    return {"step": step, "tentativo": run.attempt, "stato": run.status}


@app.post("/api/progetti/{project_id}/step/{step}/accetta")
def api_accept(project_id: uuid.UUID, step: int, body: AcceptIn,
               session: Session = Depends(get_session), who: str = Depends(actor)):
    accept(session, _project(session, project_id), step, who, body.nota)
    return {"step": step, "stato": "accepted"}


@app.get("/api/progetti/{project_id}/step/{step}/report")
def api_report(project_id: uuid.UUID, step: int, session: Session = Depends(get_session),
               store: BlobStore = Depends(blobstore)):
    p = _project(session, project_id)
    return Response(json.dumps(load_report(session, p, step, store), ensure_ascii=False),
                     media_type="application/json",
                     headers={"Content-Disposition": f'attachment; filename="step{step}.json"'})


@app.get("/api/progetti/{project_id}/log")
def project_log(project_id: uuid.UUID, session: Session = Depends(get_session)):
    _project(session, project_id)
    rows = session.execute(select(AuditEntry).where(AuditEntry.project_id == str(project_id))
                           .order_by(AuditEntry.seq)).scalars()
    return [{"seq": e.seq, "ts": e.ts, "utente": e.actor, "azione": e.action,
             "dettagli": e.payload, "hash": e.hash} for e in rows]


@app.get("/api/log/verifica")
def verify_log(session: Session = Depends(get_session)):
    r = audit.verify_chain(session)
    return {"integro": r.ok, "voci": r.entries, "prima_voce_errata": r.first_bad_seq,
            "motivo": r.reason}


def _project_out(p: Project) -> dict:
    return {"id": str(p.id), "nome": p.name, "modalita": p.mode, "lingua_sorgente": p.source_language,
            "lingua_output": p.target_language, "elaborazione": p.processing,
            "creato_da": p.created_by, "creato_il": p.created_at.isoformat()}
