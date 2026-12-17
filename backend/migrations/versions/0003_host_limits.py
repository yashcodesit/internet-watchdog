"""Persist hostname cooldowns and source retry deadlines."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "host_limits",
        sa.Column("hostname", sa.String(), primary_key=True),
        sa.Column("next_allowed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("jobs", sa.Column("retry_until", sa.DateTime(timezone=True)))
    op.add_column("jobs", sa.Column("last_error", sa.String()))


def downgrade() -> None:
    op.drop_column("jobs", "last_error")
    op.drop_column("jobs", "retry_until")
    op.drop_table("host_limits")
