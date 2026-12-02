"""Worker che esegue gli step in background.  Avvio: python -m aerodoc.worker

La coda è nel database (SELECT ... FOR UPDATE SKIP LOCKED): nessun servizio in più.
Se il worker si interrompe a metà, al riavvio i lavori rimasti appesi vengono
chiusi come falliti, così la pipeline non resta bloccata in "in esecuzione".
"""
from __future__ import annotations

import logging
import time
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db, pipeline, steps
from .config import get_settings
from .models import Job, Project, StepRun
from .storage import BlobStore

log = logging.getLogger("aerodoc.worker")
ACTOR = "sistema (worker)"
STALE_AFTER = timedelta(minutes=15)


def now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(session: Session, run: StepRun) -> Job:
    job = Job(step_run_id=run.id, project_id=run.project_id, step=run.step, status="queued",
              created_at=now())
    session.add(job)
    session.flush()
    return job


def _session() -> Session:
    db.get_engine()
    return db._SessionLocal()  # type: ignore[misc]


def _fail(session: Session, job: Job, message: str):
    job.status, job.error, job.finished_at = "error", message[:4000], now()
    run = session.get(StepRun, job.step_run_id)
    if run and run.status == "running":
        pipeline.finish_step(session, run, ACTOR, False, {"errore": message[:500]})


def recover_stale(session: Session) -> int:
    stale = session.execute(select(Job).where(
        Job.status == "running", Job.heartbeat_at < now() - STALE_AFTER)).scalars().all()
    for job in stale:
        _fail(session, job, "Elaborazione interrotta (worker fermato o riavviato)")
    session.commit()
    return len(stale)


def claim(session: Session) -> Job | None:
    job = session.execute(select(Job).where(Job.status == "queued").order_by(Job.created_at)
                          .limit(1).with_for_update(skip_locked=True)).scalar_one_or_none()
    if job:
        job.status, job.started_at, job.heartbeat_at = "running", now(), now()
    session.commit()
    return job


def process(job_id) -> None:
    settings = get_settings()
    store = BlobStore(settings.storage_dir, settings.master_key)

    def progress(done: int, total: int):
        with _session() as s:
            j = s.get(Job, job_id)
            j.progress_done, j.progress_total, j.heartbeat_at = done, total, now()
            s.commit()

    with _session() as s:
        job = s.get(Job, job_id)
        project = s.get(Project, job.project_id)
        handler = steps.HANDLERS.get(job.step)
        try:
            if handler is None:
                raise pipeline.PipelineError(f"Lo Step {job.step} non è ancora implementato")
            passed, summary, digest = handler(s, project, store, progress)
            s.rollback()  # nessuna modifica pendente dalla lettura
            job = s.get(Job, job_id)
            pipeline.finish_step(s, s.get(StepRun, job.step_run_id), ACTOR, passed, summary, digest)
            job.status, job.finished_at = "done", now()
            s.commit()
        except Exception as e:  # noqa: BLE001
            s.rollback()
            log.error("Lavoro %s fallito:\n%s", job_id, traceback.format_exc())
            _fail(s, s.get(Job, job_id), f"{type(e).__name__}: {e}")
            s.commit()


def run_once() -> bool:
    with _session() as s:
        job = claim(s)
        job_id = job.id if job else None
    if job_id is None:
        return False
    process(job_id)
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with _session() as s:
        n = recover_stale(s)
    log.info("Worker avviato (%d lavori interrotti recuperati)", n)
    while True:
        if not run_once():
            time.sleep(2)


if __name__ == "__main__":
    main()
