"""Optional authenticated STARTTLS transport for account email verification."""

import ssl
from email.message import EmailMessage
from smtplib import SMTP

from app.config import Settings
from app.notifications.linking import verification_text


def configured(config: Settings) -> bool:
    return bool(
        config.smtp_host
        and config.smtp_from
        and config.smtp_username
        and config.smtp_password
    )


def send_code(config: Settings, email: str, code: str) -> None:
    if not configured(config):
        raise ValueError("SMTP is not configured")
    message = EmailMessage()
    message["Subject"] = "Verify your Internet Watchdog email"
    message["From"] = config.smtp_from
    message["To"] = email
    message.set_content(verification_text(code))
    with SMTP(config.smtp_host, config.smtp_port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(config.smtp_username, config.smtp_password.get_secret_value())
        smtp.send_message(message)
