from __future__ import annotations

import datetime
import email
import hashlib
import re
from dataclasses import dataclass, field
from email.message import Message
from email.utils import parsedate_to_datetime


@dataclass
class ParsedAttachment:
    filename: str
    content: bytes
    mime_type: str
    size_bytes: int
    content_hash: str = ""

    def __post_init__(self) -> None:
        if not self.content_hash:
            self.content_hash = hashlib.sha256(self.content).hexdigest()


@dataclass
class ParsedEmail:
    message_id: str | None
    from_address: str
    subject: str
    body_text: str
    body_html: str | None
    received_at: datetime.datetime | None
    imap_uid: str
    # Extracted student info
    student_name: str | None = None
    student_id: str | None = None
    # Extracted assignment keyword from subject
    assignment_keyword: str | None = None
    attachments: list[ParsedAttachment] = field(default_factory=list)


def decode_header_value(value: str) -> str:
    """Decode RFC 2047 encoded header values."""
    decoded_parts: list[str] = []
    for part, charset in email.header.decode_header(value):
        if isinstance(part, bytes):
            try:
                decoded_parts.append(part.decode(charset or "utf-8", errors="replace"))
            except (LookupError, UnicodeDecodeError):
                decoded_parts.append(part.decode("utf-8", errors="replace"))
        else:
            decoded_parts.append(str(part))
    return "".join(decoded_parts)


def _extract_text_from_part(part: Message) -> str:
    """Recursively extract plain text from a MIME part."""
    texts: list[str] = []
    if part.is_multipart():
        for subpart in part.get_payload():
            texts.append(_extract_text_from_part(subpart))
    else:
        content_type = part.get_content_type()
        payload = part.get_payload(decode=True)
        if payload and content_type == "text/plain":
            charset = part.get_content_charset() or "utf-8"
            try:
                texts.append(payload.decode(charset, errors="replace"))
            except (LookupError, UnicodeDecodeError):
                texts.append(payload.decode("utf-8", errors="replace"))
    return "\n".join(texts)


def _extract_html_from_part(part: Message) -> str | None:
    if part.is_multipart():
        for subpart in part.get_payload():
            result = _extract_html_from_part(subpart)
            if result:
                return result
    elif part.get_content_type() == "text/html":
        payload = part.get_payload(decode=True)
        if payload:
            charset = part.get_content_charset() or "utf-8"
            try:
                return payload.decode(charset, errors="replace")
            except (LookupError, UnicodeDecodeError):
                return payload.decode("utf-8", errors="replace")
    return None


def _extract_attachments(msg: Message) -> list[ParsedAttachment]:
    attachments: list[ParsedAttachment] = []
    if msg.is_multipart():
        for part in msg.walk():
            content_disposition = str(part.get("Content-Disposition", ""))
            if "attachment" in content_disposition:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                filename = part.get_filename()
                if filename is None:
                    continue
                filename = decode_header_value(filename)
                mime_type = part.get_content_type()
                attachments.append(
                    ParsedAttachment(
                        filename=filename,
                        content=payload,
                        mime_type=mime_type,
                        size_bytes=len(payload),
                    )
                )
    return attachments


# Student ID: 8-12 digit numbers, no \b since Chinese chars are \w in Unicode
_STUDENT_ID_PATTERN = re.compile(r"(?<!\d)(\d{8,12})(?!\d)")
# Name pattern: 2-4 Chinese characters after explicit label
_NAME_PATTERN_CN = re.compile(r"姓名[：:]\s*([一-鿿]{2,4})")
_NAME_PATTERN_EN = re.compile(r"(?:姓名|Name)[：:]\s*([A-Za-z\s]{2,30})", re.IGNORECASE)
# Free-text name: Chinese name after 我是/我叫/我的名字是
_NAME_SELF_PATTERN = re.compile(r"(?:我是|我叫|我的名字是?)\s*([一-鿿]{2,4})")
# Also try: "学号2021001002" or "学号：2021001002"
_STUDENT_ID_LABEL_PATTERN = re.compile(r"学号[：:]*\s*(\d{8,12})")
# Assignment keyword extraction (case-insensitive)
_ASSIGNMENT_PATTERN = re.compile(r"(?:作业|Assignment|HW|homework)\s*[：:]*\s*(\S+)", re.IGNORECASE)


def extract_student_info(text: str) -> tuple[str | None, str | None]:
    """Extract student name and ID from text (subject + body)."""
    student_id: str | None = None
    student_name: str | None = None

    # Try labeled student ID first, then bare number
    id_match = _STUDENT_ID_LABEL_PATTERN.search(text)
    if not id_match:
        id_match = _STUDENT_ID_PATTERN.search(text)
    if id_match:
        student_id = id_match.group(1)

    # Try explicit "姓名: XXX" patterns first
    name_match = _NAME_PATTERN_CN.search(text)
    if not name_match:
        name_match = _NAME_PATTERN_EN.search(text)
    if not name_match:
        name_match = _NAME_SELF_PATTERN.search(text)

    if name_match:
        student_name = name_match.group(1).strip()

    return student_name, student_id


def extract_assignment_keyword(subject: str) -> str | None:
    """Try to extract assignment identifier from subject line."""
    match = _ASSIGNMENT_PATTERN.search(subject)
    if match:
        return match.group(1)
    # Fallback: use the whole subject as the keyword for matching
    return None


def parse_raw_email(raw_bytes: bytes, imap_uid: str) -> ParsedEmail:
    msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)

    message_id = str(msg.get("Message-ID", "")).strip() or None
    from_addr = decode_header_value(str(msg.get("From", "")))
    subject = decode_header_value(str(msg.get("Subject", "")))
    body_text = _extract_text_from_part(msg)
    body_html = _extract_html_from_part(msg)

    date_str = str(msg.get("Date", ""))
    received_at = None
    if date_str:
        try:
            received_at = parsedate_to_datetime(date_str)
        except (ValueError, TypeError):
            pass

    attachments = _extract_attachments(msg)

    # Extract student info from subject + body
    search_text = f"{subject}\n{body_text}"
    student_name, student_id = extract_student_info(search_text)

    assignment_keyword = extract_assignment_keyword(subject)

    return ParsedEmail(
        message_id=message_id,
        from_address=from_addr,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        received_at=received_at,
        imap_uid=imap_uid,
        student_name=student_name,
        student_id=student_id,
        assignment_keyword=assignment_keyword,
        attachments=attachments,
    )
