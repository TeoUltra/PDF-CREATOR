"""Macchina a stati della pipeline.

Regole garantite qui (e coperte dai test):
- uno step parte solo se il precedente è verde (passed) o accettato manualmente;
- un'accettazione manuale richiede una nota motivata ed è registrata nel log;
- se uno step a monte viene rieseguito (es. ritorno allo Step 4 dallo Step 7),
  tutti gli step a valle diventano "da rifare" (stale);
- l'export è possibile solo con tutti gli step precedenti verdi o accettati.
"""
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import get_settings
from .models import Project, StepRun


@dataclass(frozen=True)
class StepDef:
    number: int
    code: str
    name: str
    kind: str  # deterministico | ai | misto | umano
    modes: frozenset[str]


ALL = frozenset({"A", "B"})
STEPS: tuple[StepDef, ...] = (
    StepDef(1, "extraction", "Estrazione", "deterministico", ALL),
    StepDef(2, "extraction_check", "Verifica completezza estrazione", "deterministico", ALL),
    StepDef(3, "concept_map", "Mappa dei concetti", "ai", ALL),
    StepDef(4, "writing", "Scrittura", "ai", ALL),
    StepDef(5, "coverage", "Verifica copertura", "misto", ALL),
    StepDef(6, "fact_check", "Fact-check doppio", "ai", ALL),
    StepDef(7, "originality", "Originalità", "misto", frozenset({"B"})),
    StepDef(8, "language", "Lingua", "misto", ALL),
    StepDef(9, "human_review", "Revisione umana", "umano", ALL),
    StepDef(10, "export", "Export", "deterministico", ALL),
)
OK_STATUSES = {"passed", "accepted"}
STATUS_IT = {"pending": "da eseguire", "running": "in esecuzione", "passed": "verde",
             "failed": "non superato", "accepted": "accettato con nota", "stale": "da rifare"}


class PipelineError(Exception):
    pass


def steps_for(mode: str) -> list[StepDef]:
    return [s for s in STEPS if mode in s.modes]


def _latest(session: Session, project_id, step: int) -> StepRun | None:
    return session.execute(
        select(StepRun).where(StepRun.project_id == project_id, StepRun.step == step)
        .order_by(StepRun.attempt.desc()).limit(1)
    ).scalar_one_or_none()


@dataclass
class StepState:
    step: StepDef
    status: str  # pending | running | passed | failed | accepted | stale
    run: StepRun | None


def status(session: Session, project: Project) -> list[StepState]:
    states: list[StepState] = []
    upstream_done: datetime | None = None
    upstream_stale = False
    for sd in steps_for(project.mode):
        run = _latest(session, project.id, sd.number)
        if run is None:
            st = "pending"
        elif upstream_stale or (upstream_done and run.started_at < upstream_done):
            st = "stale"
        else:
            st = run.status
        states.append(StepState(sd, st, run))
        upstream_stale = st not in OK_STATUSES
        upstream_done = run.finished_at if run else None
    return states


def can_start(session: Session, project: Project, step: int) -> tuple[bool, str]:
    states = status(session, project)
    idx = next((i for i, s in enumerate(states) if s.step.number == step), None)
    if idx is None:
        return False, f"Lo step {step} non è previsto in Modalità {project.mode}"
    if states[idx].status == "running":
        return False, f"Lo step {step} è già in esecuzione"
    if idx > 0 and states[idx - 1].status not in OK_STATUSES:
        prev = states[idx - 1]
        return False, (f"Lo step {prev.step.number} ({prev.step.name}) deve essere verde "
                       f"o accettato manualmente (stato attuale: {STATUS_IT[prev.status]})")
    return True, ""


def start_step(session: Session, project: Project, step: int, actor: str) -> StepRun:
    ok, why = can_start(session, project, step)
    if not ok:
        raise PipelineError(why)
    last = _latest(session, project.id, step)
    run = StepRun(project_id=project.id, step=step, attempt=(last.attempt + 1) if last else 1,
                  status="running", started_at=datetime.now(timezone.utc), summary={})
    session.add(run)
    session.flush()
    audit.append(session, actor, "step.start", {"step": step, "attempt": run.attempt},
                 project_id=project.id)
    return run


def finish_step(session: Session, run: StepRun, actor: str, passed: bool,
                summary: dict, report_sha256: str | None = None) -> StepRun:
    if run.status != "running":
        raise PipelineError("Lo step non è in esecuzione")
    run.status = "passed" if passed else "failed"
    run.summary = summary
    run.report_sha256 = report_sha256
    run.finished_at = datetime.now(timezone.utc)
    audit.append(session, actor, "step.finish",
                 {"step": run.step, "attempt": run.attempt, "status": run.status,
                  "report_sha256": report_sha256}, project_id=run.project_id)
    return run


def accept_step(session: Session, run: StepRun, actor: str, note: str) -> StepRun:
    project = session.get(Project, run.project_id)
    current = next(s for s in status(session, project) if s.step.number == run.step)
    if run.status != "failed" or current.run is None or current.run.id != run.id \
            or current.status != "failed":
        raise PipelineError("Si può accettare manualmente solo l'ultimo tentativo non superato "
                            "di uno step ancora valido")
    note = (note or "").strip()
    if len(note) < get_settings().min_override_note_chars:
        raise PipelineError("Serve una nota motivata per l'accettazione manuale")
    run.status, run.override_note, run.override_by = "accepted", note, actor
    run.finished_at = datetime.now(timezone.utc)
    audit.append(session, actor, "step.accept_override",
                 {"step": run.step, "attempt": run.attempt, "note": note},
                 project_id=run.project_id)
    return run
