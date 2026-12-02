"""Coda dei lavori per gli step eseguiti in background.

Revision ID: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0002"
down_revision = "0001"


def upgrade():
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("step_run_id", UUID(as_uuid=True), sa.ForeignKey("step_runs.id"), nullable=False, unique=True),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("step", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("progress_done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("progress_total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("created_at", ts, nullable=False),
        sa.Column("started_at", ts, nullable=True),
        sa.Column("heartbeat_at", ts, nullable=True),
        sa.Column("finished_at", ts, nullable=True),
        sa.CheckConstraint("status IN ('queued','running','done','error')", name="ck_job_status"),
    )
    op.create_index("ix_jobs_queue", "jobs", ["status", "created_at"])


def downgrade():
    op.drop_table("jobs")
