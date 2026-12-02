import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerodoc import pipeline
from aerodoc.models import Project
from aerodoc.pipeline import PipelineError

NOTA = "Discrepanza dovuta a pagina bianca intenzionale nel sorgente"


@pytest.fixture
def project(session):
    p = Project(name="Test", mode="B", created_by="mario")
    session.add(p)
    session.commit()
    return p


def run_ok(session, p, step):
    r = pipeline.start_step(session, p, step, "mario")
    return pipeline.finish_step(session, r, "mario", True, {})


def states(session, p):
    return {s.step.number: s.status for s in pipeline.status(session, p)}


def test_modalita_b_ha_dieci_step_e_a_nove():
    assert [s.number for s in pipeline.steps_for("B")] == list(range(1, 11))
    assert 7 not in [s.number for s in pipeline.steps_for("A")]


def test_non_si_puo_saltare_uno_step(session, project):
    with pytest.raises(PipelineError, match="step 1"):
        pipeline.start_step(session, project, 2, "mario")
    run_ok(session, project, 1)
    with pytest.raises(PipelineError):
        pipeline.start_step(session, project, 3, "mario")


def test_step_fallito_blocca_finche_non_accettato_con_nota(session, project):
    r = pipeline.start_step(session, project, 1, "mario")
    pipeline.finish_step(session, r, "mario", False, {"pagine_con_flag": 3})
    with pytest.raises(PipelineError):
        pipeline.start_step(session, project, 2, "mario")
    with pytest.raises(PipelineError, match="nota"):
        pipeline.accept_step(session, r, "mario", "ok")
    pipeline.accept_step(session, r, "mario", NOTA)
    assert pipeline.start_step(session, project, 2, "mario").status == "running"


def test_rieseguire_uno_step_invalida_quelli_a_valle(session, project):
    for s in range(1, 8):
        run_ok(session, project, s)
    # Lo Step 7 rimanda allo Step 4: 4 viene rieseguito.
    run_ok(session, project, 4)
    st = states(session, project)
    assert st[4] == "passed" and st[3] == "passed"
    assert st[5] == st[6] == st[7] == "stale"
    with pytest.raises(PipelineError):
        pipeline.start_step(session, project, 6, "mario")
    run_ok(session, project, 5)
    assert states(session, project)[5] == "passed"


def test_export_solo_con_tutto_verde(session, project):
    for s in range(1, 10):
        run_ok(session, project, s)
    assert pipeline.can_start(session, project, 10)[0]


def test_non_si_accetta_un_tentativo_superato(session, project):
    r = pipeline.start_step(session, project, 1, "mario")
    pipeline.finish_step(session, r, "mario", False, {})
    run_ok(session, project, 1)
    with pytest.raises(PipelineError):
        pipeline.accept_step(session, r, "mario", NOTA)


def test_modalita_non_modificabile(session, project):
    with pytest.raises(DBAPIError, match="non è modificabile"):
        session.execute(text("UPDATE projects SET mode='A'"))
