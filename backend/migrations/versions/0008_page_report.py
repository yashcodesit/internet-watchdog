"""Keep the latest comparison independently of alert delivery."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("watch_state", sa.Column("latest_report", JSONB, nullable=True))


def downgrade():
    op.drop_column("watch_state", "latest_report")
