import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerodoc import audit


def test_catena_valida(session):
    for i in range(5):
        audit.append(session, "mario", "test.azione", {"i": i, "nota": "àèì"})
    session.commit()
    r = audit.verify_chain(session)
    assert r.ok and r.entries == 5


def test_update_e_delete_bloccati_dal_db(session):
    audit.append(session, "mario", "x", {})
    session.commit()
    for sql in ("UPDATE audit_log SET actor='hacker'", "DELETE FROM audit_log",
                "TRUNCATE audit_log"):
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text(sql))
        session.rollback()


def test_manomissione_rilevata(session, engine):
    for i in range(3):
        audit.append(session, "mario", "x", {"i": i})
    session.commit()
    # Simula un attaccante con accesso da superutente che disattiva il trigger.
    with engine.begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_no_update_delete"))
        c.execute(text("UPDATE audit_log SET payload=:p WHERE seq=2"), {"p": '{"i":99}'})
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_no_update_delete"))
    session.expire_all()
    r = audit.verify_chain(session)
    assert not r.ok and r.first_bad_seq == 2


def test_cancellazione_rilevata(session, engine):
    for i in range(3):
        audit.append(session, "mario", "x", {"i": i})
    session.commit()
    with engine.begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_no_update_delete"))
        c.execute(text("DELETE FROM audit_log WHERE seq=2"))
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_no_update_delete"))
    session.expire_all()
    assert not audit.verify_chain(session).ok
