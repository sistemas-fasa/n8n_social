"""add metric tracking windows and views metric

Revision ID: 20260622_0002
Revises: 20260622_0001
Create Date: 2026-06-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260622_0002"
down_revision: Union[str, None] = "20260622_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

window_status_check = "'pending','due','missed','captured','error'"


def upgrade() -> None:
    op.add_column(
        "social_metric_snapshots",
        sa.Column("views", sa.Integer(), nullable=True),
    )
    op.create_table(
        "social_metric_windows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("social_post_channel_id", sa.Integer(), nullable=False),
        sa.Column("hours", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snapshot_id", sa.Integer(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claim_token", sa.String(length=64), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            f"status in ({window_status_check})",
            name="ck_social_metric_windows_status",
        ),
        sa.ForeignKeyConstraint(["social_post_channel_id"], ["social_post_channels.id"]),
        sa.ForeignKeyConstraint(["snapshot_id"], ["social_metric_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "social_post_channel_id",
            "hours",
            name="uq_social_metric_windows_channel_hours",
        ),
    )
    op.create_index(
        "ix_social_metric_windows_status_due_at",
        "social_metric_windows",
        ["status", "due_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_social_metric_windows_status_due_at",
        table_name="social_metric_windows",
    )
    op.drop_table("social_metric_windows")
    op.drop_column("social_metric_snapshots", "views")
