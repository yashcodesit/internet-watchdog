"""Run from backend with python -m app.demo. All inputs are local."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from app.adapters.base import observe
from app.adapters.html import HtmlAdapter
from app.evaluator.conditions import KeywordAppears
from app.monitor import Decision, Monitor
from app.schemas.observation import CheckContext, FailedCheck

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


RULE = KeywordAppears(keyword="Results declared")


def demo_checks() -> Iterator[tuple[str, Decision]]:
    monitor = Monitor(UUID(int=1), UUID(int=2), RULE)
    start = datetime(2026, 12, 16, 9, tzinfo=UTC)
    steps = ["notices.html", "notices.html", None, "results.html", "results.html"]
    for minute, filename in enumerate(steps):
        context = CheckContext(
            source_id=monitor.source_id,
            source_url="https://campus.example/notices",
            fetched_at=start + timedelta(minutes=minute),
        )
        if filename is None:
            check = FailedCheck(**context.model_dump(), reason="fetch")
        else:
            check = observe(HtmlAdapter(), context, (FIXTURES / filename).read_bytes())
        yield filename or "Simulated fetch failure", monitor.process(check)


def main() -> None:
    print(f'Offline demo | Keyword "{RULE.keyword}"')
    for index, (label, decision) in enumerate(demo_checks(), start=1):
        status = decision.skipped or decision.outcomes[0].value
        print(f"{index}. {label} | {status} | events={len(decision.events)}")
        for event in decision.events:
            print(f"   {event.observed_at.isoformat()} | {event.source_url}")
            print(f"   Evidence: {event.after.text}")


if __name__ == "__main__":
    main()
