"""Log delle operazioni, non modificabile e verificabile.

Ogni voce contiene l'hash della precedente: alterare o rimuovere una voce
rompe la catena e viene rilevato da `verify_chain`. In aggiunta il database
rifiuta UPDATE, DELETE e TRUNCATE sulla tabella (trigger nella migrazione).
Per la compatibilità GDPR nel payload vanno solo identificativi e hash,
mai il contenuto dei documenti.
"""
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import AuditEntry

GENESIS = "0" * 64
_LOCK_ID = 74_147_066  # advisory lock che serializza le scritture sul log


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_hash(seq: int, ts: str, actor: str, action: str, project_id: str | None,
                 payload: str, prev_hash: str) -> str:
    material = canonical([seq, ts, actor, action, project_id, payload, prev_hash])
    return hashlib.sha256(material.encode()).hexdigest()


def append(session: Session, actor: str, action: str, payload: dict | None = None,
           project_id: str | None = None) -> AuditEntry:
    """Aggiunge una voce. Va chiamata dentro la transazione dell'operazione registrata."""
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_ID})
    last = session.execute(
        select(AuditEntry.seq, AuditEntry.hash).order_by(AuditEntry.seq.desc()).limit(1)
    ).first()
    seq = (last.seq + 1) if last else 1
    prev = last.hash if last else GENESIS
    ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    body = canonical(payload or {})
    pid = str(project_id) if project_id else None
    entry = AuditEntry(seq=seq, ts=ts, actor=actor, action=action, project_id=pid,
                       payload=body, prev_hash=prev,
                       hash=compute_hash(seq, ts, actor, action, pid, body, prev))
    session.add(entry)
    session.flush()
    return entry


@dataclass
class ChainReport:
    ok: bool
    entries: int
    first_bad_seq: int | None = None
    reason: str | None = None


def verify_chain(session: Session) -> ChainReport:
    prev, expected_seq, n = GENESIS, 1, 0
    for e in session.execute(select(AuditEntry).order_by(AuditEntry.seq)).scalars():
        n += 1
        if e.seq != expected_seq:
            return ChainReport(False, n, e.seq, f"voce mancante prima di {e.seq}")
        if e.prev_hash != prev:
            return ChainReport(False, n, e.seq, "collegamento alla voce precedente errato")
        if compute_hash(e.seq, e.ts, e.actor, e.action, e.project_id, e.payload, e.prev_hash) != e.hash:
            return ChainReport(False, n, e.seq, "contenuto alterato")
        prev, expected_seq = e.hash, expected_seq + 1
    return ChainReport(True, n)
