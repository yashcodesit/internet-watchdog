"""Count observations processed by each watch."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "watch_state",
        sa.Column("check_count", sa.BigInteger(), server_default="0", nullable=False),
    )
    # Earlier observations were shared and only the latest per-watch link survives.
    op.execute(
        "UPDATE watch_state SET check_count = 1 WHERE last_processed_observation_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("watch_state", "check_count")
