"""Schema iniziale: progetti, documenti, esecuzioni step, log immutabile.

Revision ID: 0001
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None

IMMUTABLE_SQL = """
CREATE FUNCTION audit_log_readonly() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log è append-only: % non consentito', TG_OP;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_readonly();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_log_readonly();

CREATE FUNCTION project_mode_immutable() RETURNS trigger AS $$
BEGIN
  IF NEW.mode IS DISTINCT FROM OLD.mode THEN
    RAISE EXCEPTION 'La modalità del progetto non è modificabile dopo la creazione';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER project_mode_lock BEFORE UPDATE ON projects
  FOR EACH ROW EXECUTE FUNCTION project_mode_immutable();
"""


def upgrade():
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "projects",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("mode", sa.String(1), nullable=False),
        sa.Column("source_language", sa.String(5), nullable=False),
        sa.Column("target_language", sa.String(5), nullable=False),
        sa.Column("processing", sa.String(10), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("created_at", ts, nullable=False),
        sa.CheckConstraint("mode IN ('A','B')", name="ck_project_mode"),
        sa.CheckConstraint("processing IN ('cloud','local')", name="ck_project_processing"),
    )
    op.create_table(
        "documents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("uploaded_at", ts, nullable=False),
        sa.Column("deleted_at", ts, nullable=True),
    )
    op.create_table(
        "step_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("step", sa.Integer, nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("started_at", ts, nullable=False),
        sa.Column("finished_at", ts, nullable=True),
        sa.Column("report_sha256", sa.String(64), nullable=True),
        sa.Column("summary", JSONB, nullable=False),
        sa.Column("override_note", sa.Text, nullable=True),
        sa.Column("override_by", sa.String(200), nullable=True),
        sa.UniqueConstraint("project_id", "step", "attempt"),
        sa.CheckConstraint("status IN ('running','passed','failed','accepted')", name="ck_step_status"),
    )
    op.create_table(
        "audit_log",
        sa.Column("seq", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("ts", sa.String(40), nullable=False),
        sa.Column("actor", sa.String(200), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=True, index=True),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False, unique=True),
    )
    op.execute(IMMUTABLE_SQL)


def downgrade():
    raise RuntimeError("Il downgrade dello schema iniziale distruggerebbe il log: non supportato")
