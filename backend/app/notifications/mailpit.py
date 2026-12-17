"""Send a fixture notification to the local Mailpit inbox only."""

from email.utils import make_msgid
from smtplib import SMTP

from app.monitor import Event
from app.notifications.smtp import alert_message
from app.notifications.templates import render


def send_test(event: Event) -> str:
    message = alert_message(
        "preview@example.test", render(event), make_msgid(domain="example.test")
    )
    message["From"] = "Internet Watchdog <watchdog@example.test>"
    with SMTP("127.0.0.1", 1025, timeout=5) as smtp:
        smtp.send_message(message)
    return str(message["Message-ID"])


def main() -> None:
    from app.demo import demo_checks

    (event,) = [event for _, decision in demo_checks() for event in decision.events]
    try:
        message_id = send_test(event)
    except OSError as exc:
        raise SystemExit(
            "Local delivery failed. Check Docker with docker compose ps mailpit."
        ) from exc
    print(f"Mailpit accepted {message_id} at http://127.0.0.1:8025")


if __name__ == "__main__":
    main()
