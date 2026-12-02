import os

import pytest

os.environ.setdefault("AERODOC_DATABASE_URL",
                      "postgresql+psycopg://aerodoc:aerodoc@localhost:5432/aerodoc_test")
os.environ.setdefault("AERODOC_MASTER_KEY", "ZmFrZS10ZXN0LWtleS0zMi1ieXRlcy0tLS0tLS0tLS0=")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from aerodoc import db  # noqa: E402
from aerodoc.config import get_settings  # noqa: E402


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """Schema pulito per ogni test: il log è append-only, quindi si ricrea lo schema."""
    monkeypatch.setenv("AERODOC_STORAGE_DIR", str(tmp_path / "blobs"))
    get_settings.cache_clear()
    url = get_settings().database_url
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config("alembic.ini")
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    db._engine = None
    yield eng
    eng.dispose()
    if db._engine is not None:
        db._engine.dispose()
        db._engine = None


@pytest.fixture
def session(engine):
    with Session(engine, expire_on_commit=False) as s:
        yield s
