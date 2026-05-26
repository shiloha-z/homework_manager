from __future__ import annotations

import asyncio
import email
import logging
from typing import AsyncIterator

import aioimaplib

from app.config import settings

logger = logging.getLogger(__name__)


class IMAPClient:
    def __init__(self) -> None:
        self._client: aioimaplib.IMAP4_SSL | None = None

    async def connect(self) -> None:
        self._client = aioimaplib.IMAP4_SSL(
            host=settings.imap_host,
            port=settings.imap_port,
        )
        await self._client.wait_hello_from_server()
        await self._client.login(settings.imap_username, settings.imap_password)
        await self._client.select("INBOX")
        logger.info("IMAP connected and INBOX selected")

    async def disconnect(self) -> None:
        if self._client:
            try:
                await self._client.logout()
            except Exception:
                pass
            self._client = None

    async def fetch_unprocessed_uids(self) -> list[str]:
        """Fetch UIDs of all messages in INBOX. Returns all UIDs;
        deduplication against DB is done in the processor."""
        if not self._client:
            raise RuntimeError("IMAP client not connected")

        result = await self._client.uid_search("ALL")
        if result.result != "OK":
            logger.warning("IMAP SEARCH failed: %s", result)
            return []

        uids = result.lines[0].decode("utf-8").split() if result.lines else []
        logger.info("Found %d messages in INBOX", len(uids))
        return [uid.decode("utf-8") if isinstance(uid, bytes) else str(uid) for uid in uids]

    async def fetch_message_by_uid(self, uid: str) -> bytes | None:
        """Fetch raw message bytes by UID."""
        if not self._client:
            raise RuntimeError("IMAP client not connected")

        result = await self._client.uid_fetch(uid, "(RFC822)")
        if result.result != "OK":
            logger.warning("IMAP FETCH failed for UID %s: %s", uid, result)
            return None

        # aioimaplib returns fetch results in lines
        raw_data: list[bytes] = []
        for line in result.lines:
            if isinstance(line, bytes):
                raw_data.append(line)
            elif hasattr(line, "__iter__") and not isinstance(line, (str, bytes)):
                # Sequence of byte sequences from a fetch response
                for item in line:
                    if isinstance(item, bytes):
                        raw_data.append(item)

        full = b"\r\n".join(raw_data)

        # Extract the RFC822 body from the fetch response
        msg = email.message_from_bytes(full)
        # If the fetch response wrapped it, extract payload
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                if content_type == "message/rfc822":
                    payload = part.get_payload(decode=True)
                    if payload:
                        return payload
        # For non-multipart, the whole thing might be the message
        # Let's try to find the actual message
        if full.startswith(b"* ") or b" FETCH " in full:
            # Parse the FETCH response to extract the RFC822 part
            import re as _re

            match = _re.search(rb"\{(\d+)\}\r?\n", full)
            if match:
                size = int(match.group(1))
                start = match.end()
                return full[start : start + size]

        return full

    async def mark_seen(self, uid: str) -> None:
        """Mark a message as seen by UID."""
        if not self._client:
            return
        if settings.mark_seen_on_process:
            await self._client.uid_store(uid, "+FLAGS", "(\\Seen)")
