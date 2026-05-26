from __future__ import annotations

import email
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

from app.worker.email_parser import (
    ParsedEmail,
    extract_assignment_keyword,
    extract_student_info,
    parse_raw_email,
)


def _build_test_email(
    from_addr: str = "student@example.com",
    subject: str = "作业1 张三 2021001001",
    body: str = "姓名：张三\n学号：2021001001\n\n请查收附件。",
    attachments: list[tuple[str, bytes, str]] | None = None,
) -> bytes:
    msg = MIMEMultipart()
    msg["From"] = from_addr
    msg["Subject"] = subject
    msg["Message-ID"] = "<test123@example.com>"
    msg["Date"] = "Mon, 26 May 2025 10:00:00 +0000"
    msg.attach(MIMEText(body, "plain", "utf-8"))

    if attachments:
        for filename, content, mime_type in attachments:
            part = MIMEBase(*mime_type.split("/", 1), filename=filename)
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=filename)
            msg.attach(part)

    return msg.as_bytes()


class TestExtractStudentInfo:
    def test_extract_from_explicit_labels(self):
        text = "姓名：张三\n学号：2021001001\n作业内容如下"
        name, sid = extract_student_info(text)
        assert name == "张三"
        assert sid == "2021001001"

    def test_extract_from_self_intro(self):
        text = "我是李四，学号是2021001002，这是我的作业"
        name, sid = extract_student_info(text)
        assert name == "李四"
        assert sid == "2021001002"

    def test_extract_id_only(self):
        text = "提交作业，学号2021001003"
        name, sid = extract_student_info(text)
        assert name is None
        assert sid == "2021001003"

    def test_extract_nothing(self):
        text = "请查收附件"
        name, sid = extract_student_info(text)
        assert name is None
        assert sid is None

    def test_extract_name_with_colon(self):
        text = "姓名:王五 学号:2021001004"
        name, sid = extract_student_info(text)
        assert name == "王五"
        assert sid == "2021001004"


class TestExtractAssignmentKeyword:
    def test_extract_from_subject(self):
        kw = extract_assignment_keyword("作业1 张三 2021001001")
        assert kw == "1"

    def test_extract_homework_label(self):
        kw = extract_assignment_keyword("Homework 3 submission")
        assert kw == "3"

    def test_no_keyword(self):
        kw = extract_assignment_keyword("提交文件")
        assert kw is None


class TestParseRawEmail:
    def test_parse_basic_email(self):
        raw = _build_test_email()
        parsed = parse_raw_email(raw, "12345")

        assert parsed.imap_uid == "12345"
        assert parsed.message_id == "<test123@example.com>"
        assert parsed.from_address == "student@example.com"
        assert parsed.subject == "作业1 张三 2021001001"
        assert "张三" in parsed.body_text
        assert parsed.student_name == "张三"
        assert parsed.student_id == "2021001001"
        assert parsed.assignment_keyword == "1"
        assert parsed.received_at is not None
        from datetime import datetime, timezone
        assert isinstance(parsed.received_at, datetime)
        assert parsed.received_at.year == 2025

    def test_parse_email_with_attachment(self):
        raw = _build_test_email(
            attachments=[("report.pdf", b"%PDF-1.4 fake pdf content", "application/pdf")]
        )
        parsed = parse_raw_email(raw, "1")

        assert len(parsed.attachments) == 1
        att = parsed.attachments[0]
        assert att.filename == "report.pdf"
        assert att.mime_type == "application/pdf"
        assert att.size_bytes > 0
        assert len(att.content_hash) == 64

    def test_parse_email_no_attachments(self):
        raw = _build_test_email()
        parsed = parse_raw_email(raw, "1")
        assert parsed.attachments == []

    def test_parse_email_missing_student_info(self):
        raw = _build_test_email(subject="作业提交", body="请查收")
        parsed = parse_raw_email(raw, "1")
        assert parsed.student_name is None
        assert parsed.student_id is None
