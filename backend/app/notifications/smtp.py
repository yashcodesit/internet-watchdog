"""Authenticated STARTTLS transport for verification and alerts."""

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
