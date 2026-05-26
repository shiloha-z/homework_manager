from __future__ import annotations

import datetime
import logging
import re as _re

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
        login_result = await self._client.login(
            settings.imap_username, settings.imap_password
        )
        if login_result.result != "OK":
            error_msg = (
                str(login_result.lines) if login_result.lines else "unknown error"
            )
            raise RuntimeError(
                f"IMAP login failed: {error_msg}. "
                "Check IMAP_HOST, IMAP_PORT, IMAP_USERNAME, and IMAP_PASSWORD in .env"
            )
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
        if not self._client:
            raise RuntimeError("IMAP client not connected")

        result = await self._client.uid_search("UNSEEN")
        if result.result != "OK":
            logger.warning("IMAP SEARCH failed: %s", result)
            return []

        uids: list[str] = []
        for line in result.lines:
            if isinstance(line, bytes):
                uids.extend(line.decode("utf-8").split())
            elif isinstance(line, str):
                uids.extend(line.split())
        logger.info("Found %d unseen messages", len(uids))
        return uids

    async def fetch_message_by_uid(self, uid: str) -> bytes | None:
        if not self._client:
            raise RuntimeError("IMAP client not connected")

        result = await self._client.uid("fetch", uid, "(RFC822)")
        if result.result != "OK":
            logger.warning("IMAP FETCH failed for UID %s: %s", uid, result)
            return None

        # aioimaplib 2.x: email body is in bytearray line
        for line in result.lines:
            if isinstance(line, bytearray):
                return bytes(line)

        # Fallback: collect all bytes and extract literal
        all_bytes = b""
        for line in result.lines:
            if isinstance(line, (bytes, bytearray)):
                all_bytes += bytes(line)

        match = _re.search(rb"RFC822\s*\{(\d+)\}", all_bytes)
        if match:
            size = int(match.group(1))
            start = match.end()
            if all_bytes[start:start+2] == b"\r\n":
                start += 2
            elif all_bytes[start:start+1] == b"\n":
                start += 1
            content = all_bytes[start : start + size]
            if content:
                return content

        return all_bytes

    async def mark_seen(self, uid: str) -> None:
        if not self._client or not settings.mark_seen_on_process:
            return
        try:
            await self._client.uid("store", uid, "+FLAGS", "(\\Seen)")
        except Exception:
            logger.debug("Failed to mark UID %s as seen", uid, exc_info=True)
