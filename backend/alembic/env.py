from alembic import context
from sqlalchemy import create_engine

from aerodoc.config import get_settings
from aerodoc.db import Base
from aerodoc import models  # noqa: F401  (registra le tabelle)

url = context.config.attributes.get("database_url") or get_settings().database_url
engine = create_engine(url)
with engine.begin() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
