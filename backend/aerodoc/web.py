"""Interfaccia web in italiano (pagine generate dal server)."""
from __future__ import annotations

import json
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import api, audit, completeness, extraction, pipeline, revision, steps
from .config import get_settings
from .db import get_session
from .models import AuditEntry, Document, Project
from .storage import BlobStore

app = api.app
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

STATI = pipeline.STATUS_IT
GRAVITA = {"errore": "Errore", "avviso": "Avviso", "info": "Info"}
templates.env.globals.update(STATI=STATI, GRAVITA=GRAVITA)


def web_user(request: Request) -> str:
    return (request.cookies.get("utente") or get_settings().local_user).strip()[:200]


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, {"utente": web_user(request), **ctx})


def back(url: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    if msg:
        url += ("&" if "?" in url else "?") + "msg=" + quote(msg)
    if err:
        url += ("&" if "?" in url else "?") + "err=" + quote(err)
    return RedirectResponse(url, status_code=303)


@lru_cache(maxsize=2)
def _decrypted(digest: str) -> bytes:
    s = get_settings()
    return BlobStore(s.storage_dir, s.master_key).get(digest)


# ------------------------------------------------------------------ pagine

@app.get("/", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)):
    projects = session.execute(select(Project).order_by(Project.created_at.desc())).scalars().all()
    return render(request, "home.html", progetti=projects,
                  modalita_attive=get_settings().enabled_modes, dichiarazione=api.DICHIARAZIONE)


@app.post("/utente")
def set_user(nome: str = Form(...), ritorno: str = Form("/")):
    resp = back(ritorno if ritorno.startswith("/") else "/")
    resp.set_cookie("utente", nome.strip()[:200], httponly=True, samesite="strict")
    return resp


@app.post("/progetti")
async def web_create(request: Request, file: UploadFile, nome: str = Form(...),
                     modalita: str = Form(...), lingua_sorgente: str = Form("en"),
                     lingua_output: str = Form("en"), licenza: UploadFile | None = None,
                     dichiaro: str = Form(""), session: Session = Depends(get_session),
                     store: BlobStore = Depends(api.blobstore)):
    who = web_user(request)
    data = await file.read(api.MAX_PDF_BYTES + 1)
    if not data.startswith(b"%PDF-"):
        return back("/", err="Il file caricato non è un PDF")
    lic = await licenza.read(api.MAX_PDF_BYTES + 1) if licenza is not None and licenza.filename else b""
    if modalita == "A" and (not dichiaro or not lic):
        return back("/", err="Modalità A: servono la dichiarazione dei diritti e il file della licenza")
    try:
        p = api.create(session, api.ProjectIn(name=nome, mode=modalita, source_language=lingua_sorgente,
                                              target_language=lingua_output), who)
        if modalita == "A":
            api.save_license(session, p, lic, licenza.filename, True, who, store)
        api.save_source(session, p, data, file.filename, who, store)
    except HTTPException as e:
        session.rollback()
        return back("/", err=e.detail)
    return back(f"/progetti/{p.id}", msg="Progetto creato e documento caricato")


@app.get("/progetti/{project_id}", response_class=HTMLResponse)
def dashboard(request: Request, project_id: uuid.UUID, session: Session = Depends(get_session),
              store: BlobStore = Depends(api.blobstore)):
    p = api._project(session, project_id)
    doc = session.execute(select(Document).where(Document.project_id == p.id,
                                                 Document.role == "source")).scalar_one_or_none()
    states = pipeline.status(session, p)
    rows = []
    for st in states:
        ok, why = pipeline.can_start(session, p, st.step.number)
        implemented = st.step.number in steps.implemented(p.mode)
        rows.append({"s": st, "avviabile": ok and implemented,
                     "motivo": why if implemented else "Disponibile nelle prossime fasi",
                     "avanzamento": api._progress(session, st.run)})
    running = any(r["s"].status == "running" for r in rows)
    stima = steps.cost_estimate(session, p, store) if p.mode == "A" else None
    spesa = round(sum((st.run.summary or {}).get("costo_usd", 0) or 0 for st in states if st.run), 4)
    return render(request, "dashboard.html", p=p, doc=doc, righe=rows, aggiorna=running,
                  min_nota=get_settings().min_override_note_chars, stima=stima, spesa=spesa,
                  licenza=steps.license_document(session, p), con_report=REPORT_VIEWS)


@app.post("/progetti/{project_id}/step/{step}/avvia")
def web_start(request: Request, project_id: uuid.UUID, step: int,
              session: Session = Depends(get_session)):
    try:
        api.start_and_enqueue(session, api._project(session, project_id), step, web_user(request))
    except HTTPException as e:
        return back(f"/progetti/{project_id}", err=e.detail)
    return back(f"/progetti/{project_id}", msg=f"Step {step} avviato")


@app.post("/progetti/{project_id}/step/{step}/accetta")
def web_accept(request: Request, project_id: uuid.UUID, step: int, nota: str = Form(""),
               session: Session = Depends(get_session)):
    try:
        api.accept(session, api._project(session, project_id), step, web_user(request), nota)
    except HTTPException as e:
        return back(f"/progetti/{project_id}", err=e.detail)
    return back(f"/progetti/{project_id}", msg=f"Step {step} accettato con nota")


@app.get("/progetti/{project_id}/step/1", response_class=HTMLResponse)
def step1_view(request: Request, project_id: uuid.UUID, session: Session = Depends(get_session),
               store: BlobStore = Depends(api.blobstore)):
    p = api._project(session, project_id)
    rep = api.load_report(session, p, 1, store)
    return render(request, "step1.html", p=p, r=rep)


@app.get("/progetti/{project_id}/step/2", response_class=HTMLResponse)
def step2_view(request: Request, project_id: uuid.UUID, filtro: str = "flag",
               session: Session = Depends(get_session), store: BlobStore = Depends(api.blobstore)):
    p = api._project(session, project_id)
    rep = api.load_report(session, p, 2, store)
    pages = rep["pagine"]
    if filtro == "errori":
        pages = [pg for pg in pages if any(f["gravita"] == "errore" for f in pg["flag"])]
    elif filtro == "flag":
        pages = [pg for pg in pages if pg["flag"]]
    return render(request, "step2.html", p=p, r=rep, pagine=pages, filtro=filtro)


REPORT_VIEWS = (1, 2, 3, 4)


@app.get("/progetti/{project_id}/step/{step}", response_class=HTMLResponse)
def ai_step_view(request: Request, project_id: uuid.UUID, step: int, filtro: str = "flag",
                 session: Session = Depends(get_session), store: BlobStore = Depends(api.blobstore)):
    if step not in (3, 4):
        raise HTTPException(404, "Report non disponibile")
    p = api._project(session, project_id)
    rep = api.load_report(session, p, step, store)
    pages = rep["pagine"]
    if filtro == "errori":
        pages = [pg for pg in pages if any(f["gravita"] == "errore" for f in pg["flag"])]
    elif filtro == "flag":
        pages = [pg for pg in pages if pg["flag"]]
    return render(request, "step_ai.html", p=p, r=rep, step=step, pagine=pages, filtro=filtro)


def _diff_html(orig: str, new: str) -> str:
    """Testo riscritto con evidenziate le parole cambiate rispetto all'originale."""
    import difflib
    from markupsafe import escape
    a, b = orig.split(), new.split()
    out = []
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, [w.lower() for w in a], [w.lower() for w in b],
                                                    autojunk=False).get_opcodes():
        chunk = " ".join(str(escape(w)) for w in b[j1:j2])
        if chunk:
            out.append(chunk if op == "equal" else f"<mark>{chunk}</mark>")
    return " ".join(out)


@app.get("/progetti/{project_id}/confronto/{page_no}", response_class=HTMLResponse)
def compare_view(request: Request, project_id: uuid.UUID, page_no: int,
                 session: Session = Depends(get_session), store: BlobStore = Depends(api.blobstore)):
    p = api._project(session, project_id)
    s3 = api.load_report(session, p, 3, store)
    tr = next((pg for pg in s3["pagine"] if pg["pagina"] == page_no), None)
    if tr is None:
        raise HTTPException(404, "Pagina non trovata")
    rw = None
    try:
        s4 = api.load_report(session, p, 4, store)
        rw = next((pg for pg in s4["pagine"] if pg["pagina"] == page_no), None)
    except HTTPException:
        pass
    righe = []
    nuovi = {b["id"]: b for b in (rw or {}).get("blocchi", [])}
    for b in tr["blocchi"]:
        n = nuovi.get(b["id"])
        righe.append({"b": b, "nuovo": n,
                      "diff": _diff_html(b["testo"], n["testo"]) if n and n.get("riscritto") else None})
    pagine = [pg["pagina"] for pg in s3["pagine"]]
    i = pagine.index(page_no)
    return render(request, "confronto.html", p=p, tr=tr, rw=rw, righe=righe,
                  prec=pagine[i - 1] if i else None, succ=pagine[i + 1] if i + 1 < len(pagine) else None)


@app.get("/progetti/{project_id}/pagina/{page_no}", response_class=HTMLResponse)
def page_view(request: Request, project_id: uuid.UUID, page_no: int,
              session: Session = Depends(get_session), store: BlobStore = Depends(api.blobstore)):
    p = api._project(session, project_id)
    ex = api.load_report(session, p, 1, store)
    page = next((pg for pg in ex["pagine"] if pg["pagina"] == page_no), None)
    if page is None:
        raise HTTPException(404, "Pagina non trovata")
    flags = []
    try:
        rep = api.load_report(session, p, 2, store)
        flags = next((pg["flag"] for pg in rep["pagine"] if pg["pagina"] == page_no), [])
    except HTTPException:
        pass
    return render(request, "pagina.html", p=p, pg=page, flag=flags, totale=ex["pagine_pdfium"],
                  boxes=json.dumps(_boxes(page, flags)))


def _boxes(page: dict, flags: list[dict]) -> list[dict]:
    """Riquadri da evidenziare sull'immagine della pagina (coordinate in punti PDF)."""
    w, h = page.get("dimensioni_pt", [612, 792])
    out = []
    nat, ocr = page.get("nativo") or {}, page.get("ocr") or {}
    images = [im["bbox"] for im in nat.get("immagini", [])]
    # Solo le tabelle che superano i filtri dello Step 2 (gli schemi scartati non si mostrano)
    for t in completeness.real_tables(nat.get("tabelle", [])):
        out.append({"b": t["bbox"], "c": "tabella-nativo", "t": "Tabella (nativo)"})
    for t in completeness.real_ocr_tables(ocr.get("tabelle", []), ocr.get("parole_bbox", []), images):
        out.append({"b": t["bbox"], "c": "tabella-ocr", "t": "Tabella (OCR)"})
    for im in nat.get("immagini", []):
        out.append({"b": im["bbox"], "c": "immagine", "t": "Immagine"})
    for f in flags:
        if "bbox" in f["dettagli"]:
            out.append({"b": f["dettagli"]["bbox"], "c": "flag", "t": f["messaggio"]})
    return [{**o, "b": [o["b"][0] / w, o["b"][1] / h, o["b"][2] / w, o["b"][3] / h]} for o in out]


@app.get("/progetti/{project_id}/immagine/{page_no}")
def page_png(project_id: uuid.UUID, page_no: int, session: Session = Depends(get_session)):
    p = api._project(session, project_id)
    doc = steps.source_document(session, p)
    try:
        png = extraction.render_png(_decrypted(doc.sha256), page_no)
    except IndexError as e:
        raise HTTPException(404, "Pagina inesistente") from e
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/progetti/{project_id}/registro", response_class=HTMLResponse)
def log_view(request: Request, project_id: uuid.UUID, session: Session = Depends(get_session)):
    p = api._project(session, project_id)
    rows = session.execute(select(AuditEntry).where(AuditEntry.project_id == str(project_id))
                           .order_by(AuditEntry.seq)).scalars().all()
    return render(request, "registro.html", p=p, voci=rows, verifica=audit.verify_chain(session))
