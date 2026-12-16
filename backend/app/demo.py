"""Run from backend with python -m app.demo. All inputs are local."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from app.adapters.base import observe
from app.adapters.html import HtmlAdapter
from app.evaluator.conditions import KeywordAppears
from app.monitor import Monitor
from app.schemas.observation import CheckContext, FailedCheck

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def main() -> None:
    rule = KeywordAppears(keyword="Results declared")
    monitor = Monitor(UUID(int=1), UUID(int=2), rule)
    start = datetime(2026, 12, 16, 9, tzinfo=UTC)
    steps = ["notices.html", "notices.html", None, "results.html", "results.html"]
    print(f'Offline demo | Keyword "{rule.keyword}"')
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
        decision = monitor.process(check)
        status = decision.skipped or decision.outcomes[0].value
        print(
            f"{minute + 1}. {filename or 'Simulated fetch failure'} | {status} | events={len(decision.events)}"
        )
        for event in decision.events:
            print(f"   {event.observed_at.isoformat()} | {event.source_url}")
            print(f"   Evidence: {event.after.text}")


if __name__ == "__main__":
    main()
