"""Outgoing email for verification codes and password-reset links.

EMAIL_MODE=smtp sends through the configured SMTP server. EMAIL_MODE=outbox (the
development default) writes each message to data/outbox/ instead, so the flows can be
used without a mail server; the API reports which mode delivered the message.
"""
from __future__ import annotations

import logging
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

from shared.config import BASE_DIR, get_settings

log = logging.getLogger(__name__)
OUTBOX_DIR = BASE_DIR / "data" / "outbox"


class EmailDeliveryError(RuntimeError):
    pass


def delivery_mode() -> str:
    return "smtp" if get_settings().email_mode.lower() == "smtp" else "outbox"


def send_email(to: str, subject: str, body: str) -> str:
    """Send (or write to the outbox). Returns the delivery mode used."""
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    if delivery_mode() == "smtp":
        if not s.smtp_host:
            raise EmailDeliveryError("EMAIL_MODE is smtp but SMTP_HOST is not set")
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as server:
                if s.smtp_starttls:
                    server.starttls(context=ssl.create_default_context())
                if s.smtp_username:
                    server.login(s.smtp_username, s.smtp_password)
                server.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            log.error("Email delivery to %s failed: %s", to, exc)
            raise EmailDeliveryError("The email could not be sent. Please try again later.") from exc
        return "smtp"
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9@._-]", "_", to)
    # Nanosecond timestamp first so names sort in the order messages were written.
    path = OUTBOX_DIR / f"{time.time_ns():020d}-{safe}.eml"
    path.write_bytes(bytes(msg))
    shown = path.relative_to(BASE_DIR) if path.is_relative_to(BASE_DIR) else path
    log.info("Email to %s written to the development outbox: %s", to, shown)
    return "outbox"


def latest_outbox_message(to: str) -> str | None:
    """Most recent outbox message body for an address (used by tests and local development only)."""
    if not OUTBOX_DIR.exists():
        return None
    safe = re.sub(r"[^a-zA-Z0-9@._-]", "_", to)
    files = sorted(OUTBOX_DIR.glob(f"*-{safe}.eml"))
    if not files:
        return None
    from email import message_from_bytes, policy

    msg = message_from_bytes(files[-1].read_bytes(), policy=policy.default)
    return msg.get_body(preferencelist=("plain",)).get_content()


def outbox_path_hint() -> str:
    return str(Path("data") / "outbox")
