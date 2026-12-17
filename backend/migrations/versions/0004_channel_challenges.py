"""One outstanding verification per account and channel type."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_challenges",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("channel_type", sa.String(), primary_key=True),
        sa.Column("start_hash", sa.String(), unique=True),
        sa.Column("code_hash", sa.String()),
        sa.Column("destination", sa.String()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("channel_challenges")
