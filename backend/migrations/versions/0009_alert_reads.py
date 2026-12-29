"""Keep alert read status with the owning account."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("events", sa.Column("read_at", sa.DateTime(timezone=True)))
    op.create_index("ix_events_inbox", "events", ["user_id", "created_at", "id"])


def downgrade():
    op.drop_index("ix_events_inbox", table_name="events")
    op.drop_column("events", "read_at")
