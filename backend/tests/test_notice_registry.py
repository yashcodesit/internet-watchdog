from sqlalchemy import select

from app.models import Job, Source
from app.notice_registry import CANDIDATES, register_candidates
from app.watches import _public_source


def test_candidates_are_documented_and_inactive(db):
    assert register_candidates(db) == len(CANDIDATES) > 0
    assert db.scalar(select(Job)) is None
    for row in db.scalars(select(Source)):
        policy = row.access_policy
        assert not row.enabled and policy["reviewed"] is False
        assert policy["redirects"] == []
        assert all(
            policy[key]
            for key in ("robots_url", "robots", "terms", "rate", "blocker", "scope")
        )
        assert _public_source(row) is None
        row.enabled = True
        assert _public_source(row) is None


def test_registry_preserves_operator_changes(db):
    register_candidates(db)
    row = db.scalar(select(Source))
    row.access_policy = {"reviewed": False, "notes": "operator hold"}
    row.minimum_interval_seconds = 86400
    db.flush()
    assert register_candidates(db) == 0
    db.refresh(row)
    assert row.access_policy == {"reviewed": False, "notes": "operator hold"}
    assert row.minimum_interval_seconds == 86400
