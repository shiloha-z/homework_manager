from __future__ import annotations

import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiosmtplib

from app.config import settings

logger = logging.getLogger(__name__)


async def send_reply(to_address: str, subject: str, body_text: str) -> bool:
    """Send a reply email via SMTP. Returns True on success."""
    msg = MIMEMultipart("alternative")
    msg["From"] = settings.smtp_username
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.attach(MIMEText(body_text, "plain", "utf-8"))

    try:
        smtp = aiosmtplib.SMTP(
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            start_tls=settings.smtp_use_tls,
        )
        await smtp.connect()
        await smtp.login(settings.smtp_username, settings.smtp_password)
        await smtp.send_message(msg)
        await smtp.quit()
        logger.info("Reply sent to %s: %s", to_address, subject)
        return True
    except Exception:
        logger.exception("Failed to send reply to %s", to_address)
        return False
