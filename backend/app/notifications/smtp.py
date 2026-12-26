"""Authenticated STARTTLS transport for verification and alerts."""

import logging
import ssl
from email.message import EmailMessage
from email.utils import formatdate
from smtplib import SMTP

from app.config import Settings
from app.notifications.linking import verification_text
from app.notifications.templates import Alert


def configured(config: Settings) -> bool:
    return bool(
        config.smtp_host
        and config.smtp_from
        and config.smtp_username
        and config.smtp_password
    )


def send_code(config: Settings, email: str, code: str) -> None:
    message = EmailMessage()
    message["Subject"] = "Verify your Internet Watchdog email"
    message["To"] = email
    message.set_content(verification_text(code))
    send(config, message)


def recovery_message(config: Settings, email: str, code: str | None = None) -> None:
    message = EmailMessage()
    message["To"] = email
    if code:
        message["Subject"] = "Reset your Internet Watchdog password"
        message.set_content(
            f"Enter this code in Internet Watchdog within 10 minutes:\n\n{code}\n\n"
            "Never share this code. If you did not request a reset, ignore this message."
        )
    else:
        message["Subject"] = "Your Internet Watchdog password changed"
        message.set_content(
            "Your password was reset and all sessions were signed out. "
            "If this was unexpected, secure your email and reset your password immediately."
        )
    try:
        send(config, message)
    except (OSError, ValueError):
        logging.getLogger(__name__).error("Recovery email delivery failed")


def alert_message(email: str, alert: Alert, message_id: str) -> EmailMessage:
    message = EmailMessage()
    message["To"] = email
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = message_id
    message["Subject"] = alert.subject
    message.set_content(alert.text)
    message.add_alternative(alert.html, subtype="html")
    return message


def send(config: Settings, message: EmailMessage) -> None:
    if not configured(config):
        raise ValueError("SMTP is not configured")
    message["From"] = config.smtp_from
    with SMTP(config.smtp_host, config.smtp_port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(config.smtp_username, config.smtp_password.get_secret_value())
        smtp.send_message(message)
