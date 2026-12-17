"""Track claim identity, recover legacy jobs and schedule existing watches."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("last_started_at", sa.DateTime(timezone=True)))
    op.add_column("jobs", sa.Column("lease_token", sa.Uuid()))
    # Existing leases have no owner token. Respect their expiry before retrying.
    op.execute("""
        UPDATE jobs SET next_run_at = greatest(next_run_at, lease_until),
            status = 'pending', lease_until = NULL
        WHERE status = 'running'
    """)
    op.execute("UPDATE jobs SET lease_until = NULL WHERE lease_until IS NOT NULL")
    op.create_check_constraint(
        "job_lease",
        "jobs",
        "(status = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL AND last_started_at IS NOT NULL)"
        " OR (status <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
    )
    op.execute("""
        INSERT INTO jobs (source_id, next_run_at)
        SELECT DISTINCT s.id, now()
        FROM sources s
        JOIN watch_sources ws ON ws.source_id = s.id
        JOIN watches w ON w.id = ws.watch_id
        WHERE w.status = 'active' AND s.enabled
          AND s.access_policy @> '{"reviewed": true}'::jsonb
        ON CONFLICT (source_id) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_constraint("job_lease", "jobs", type_="check")
    op.drop_column("jobs", "lease_token")
    op.drop_column("jobs", "last_started_at")
