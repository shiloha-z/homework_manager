"""Integration tests for the EmailProcessor submission pipeline.

These tests use SQLite (via conftest fixtures) and mock IMAP/SMTP/agent.
"""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Assignment,
    Course,
    EmailMessage,
    ProcessingStatus,
    Student,
    Submission,
    SubmissionRule,
    SubmissionStatus,
)
from app.worker.email_parser import ParsedAttachment, ParsedEmail
from app.worker.processor import EmailProcessor, SubmissionResult


def _make_parsed_email(
    student_name: str = "张三",
    student_id: str = "2021001001",
    subject: str = "作业1 张三 2021001001",
    body: str = "姓名：张三\n学号：2021001001",
    attachments: list[ParsedAttachment] | None = None,
    assignment_keyword: str = "1",
    message_id: str = "<test@processor.test>",
) -> ParsedEmail:
    if attachments is None:
        attachments = [
            ParsedAttachment(
                filename="report.pdf",
                content=b"%PDF-1.4 test content",
                mime_type="application/pdf",
                size_bytes=1024,
            )
        ]
    return ParsedEmail(
        message_id=message_id,
        from_address="zhangsan@example.com",
        subject=subject,
        body_text=body,
        body_html=None,
        received_at=datetime.datetime(2025, 5, 26, 10, 0, 0, tzinfo=datetime.timezone.utc),
        imap_uid="999",
        student_name=student_name,
        student_id=student_id,
        assignment_keyword=assignment_keyword,
        attachments=attachments,
    )


async def _setup_test_data(db: AsyncSession):
    """Create a course, student, assignment, and rules for testing."""
    course = Course(name="测试课程", code="TEST101")
    db.add(course)
    await db.flush()

    student = Student(
        student_id="2021001001", name="张三", email="zhangsan@example.com", course_id=course.id
    )
    db.add(student)

    assignment = Assignment(title="作业1", description="第一章作业", course_id=course.id)
    db.add(assignment)
    await db.flush()

    rules = SubmissionRule(
        assignment_id=assignment.id,
        allowed_extensions=["pdf", "docx"],
        max_file_size_bytes=10 * 1024 * 1024,
        min_files=1,
        max_files=3,
    )
    db.add(rules)
    await db.commit()

    return course, student, assignment, rules


@pytest.fixture
def processor(db_session):
    """Create a processor with mocked IMAP and SMTP."""
    proc = EmailProcessor(lambda: db_session)
    return proc


@pytest.mark.asyncio
async def test_reject_missing_student_name(db_session):
    """Global identity check: reject when student_name is missing."""
    await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email(student_name=None, student_id="2021001001")
    email_msg = EmailMessage(
        imap_uid="1", from_address="test@test.com", subject="test",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    with patch("app.worker.processor.send_reply", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = True
        with patch("app.worker.processor.generate_rejection_reply", new_callable=AsyncMock) as mock_agent:
            mock_agent.return_value = "请补充姓名。"
            result = await proc._process_submission(db_session, parsed, email_msg)
            await db_session.commit()

    assert result == SubmissionResult.rejected
    assert email_msg.processing_status == ProcessingStatus.failed
    assert "姓名" in email_msg.error_message


@pytest.mark.asyncio
async def test_reject_missing_student_id(db_session):
    """Global identity check: reject when student_id is missing."""
    await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email(student_name="张三", student_id=None)
    email_msg = EmailMessage(
        imap_uid="2", from_address="test@test.com", subject="test",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    with patch("app.worker.processor.send_reply", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = True
        with patch("app.worker.processor.generate_rejection_reply", new_callable=AsyncMock) as mock_agent:
            mock_agent.return_value = "请补充学号。"
            result = await proc._process_submission(db_session, parsed, email_msg)
            await db_session.commit()

    assert result == SubmissionResult.rejected
    assert "学号" in email_msg.error_message


@pytest.mark.asyncio
async def test_reject_name_mismatch(db_session):
    """Reject when email name does not match the student record."""
    await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email(student_name="李四", student_id="2021001001")
    email_msg = EmailMessage(
        imap_uid="3", from_address="lisi@test.com", subject="test",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    with patch("app.worker.processor.send_reply", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = True
        with patch("app.worker.processor.generate_rejection_reply", new_callable=AsyncMock) as mock_agent:
            mock_agent.return_value = "姓名不匹配。"
            result = await proc._process_submission(db_session, parsed, email_msg)
            await db_session.commit()

    assert result == SubmissionResult.rejected
    assert "姓名" in email_msg.error_message


@pytest.mark.asyncio
async def test_accepted_submission_gets_approved_status(db_session):
    """Compliant submissions should be saved with approved status."""
    await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email()
    email_msg = EmailMessage(
        imap_uid="4", from_address="zhangsan@example.com", subject="作业1",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    result = await proc._process_submission(db_session, parsed, email_msg)
    await db_session.commit()

    assert result == SubmissionResult.accepted

    # Verify submission status
    sub_result = await db_session.execute(
        select(Submission).where(Submission.email_message_id == email_msg.id)
    )
    sub = sub_result.scalar_one_or_none()
    assert sub is not None
    assert sub.status == SubmissionStatus.approved


@pytest.mark.asyncio
async def test_duplicate_submission_is_detected(db_session):
    """Submitting the same file again should be flagged as duplicate."""
    course, student, assignment, rules = await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)

    # First submission
    parsed1 = _make_parsed_email()
    email_msg1 = EmailMessage(
        imap_uid="5", from_address="zhangsan@example.com", subject="作业1",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg1)
    await db_session.flush()
    result1 = await proc._process_submission(db_session, parsed1, email_msg1)
    await db_session.commit()
    assert result1 == SubmissionResult.accepted

    # Second submission with same file content
    parsed2 = _make_parsed_email(message_id="<different@test.com>")
    email_msg2 = EmailMessage(
        imap_uid="6", from_address="zhangsan@example.com", subject="作业1",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg2)
    await db_session.flush()
    result2 = await proc._process_submission(db_session, parsed2, email_msg2)
    await db_session.commit()

    assert result2 == SubmissionResult.duplicate
    assert email_msg2.processing_status == ProcessingStatus.duplicate


@pytest.mark.asyncio
async def test_multiple_assignment_matches_are_rejected(db_session):
    """When a subject keyword matches multiple assignments, reject with clear message."""
    course = Course(name="测试课程", code="TEST102")
    db_session.add(course)
    await db_session.flush()

    student = Student(
        student_id="2021001001", name="张三", email="test@test.com", course_id=course.id
    )
    db_session.add(student)

    # Two assignments with similar titles
    a1 = Assignment(title="作业1-基础篇", description="", course_id=course.id)
    a2 = Assignment(title="作业1-进阶篇", description="", course_id=course.id)
    db_session.add_all([a1, a2])
    await db_session.flush()

    rules1 = SubmissionRule(assignment_id=a1.id, allowed_extensions=["pdf"])
    rules2 = SubmissionRule(assignment_id=a2.id, allowed_extensions=["pdf"])
    db_session.add_all([rules1, rules2])
    await db_session.commit()

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email(assignment_keyword="1")
    email_msg = EmailMessage(
        imap_uid="7", from_address="test@test.com", subject="作业1",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    with patch("app.worker.processor.send_reply", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = True
        with patch("app.worker.processor.generate_rejection_reply", new_callable=AsyncMock) as mock_agent:
            mock_agent.return_value = "请明确作业名称。"
            result = await proc._process_submission(db_session, parsed, email_msg)
            await db_session.commit()

    assert result == SubmissionResult.rejected
    assert "多个作业" in email_msg.error_message


@pytest.mark.asyncio
async def test_smtp_failure_sets_reply_failed_status(db_session):
    """When SMTP fails, the ReplyLog should record failure and email status updated."""
    await _setup_test_data(db_session)

    proc = EmailProcessor(lambda: db_session)
    parsed = _make_parsed_email(student_name="李四", student_id="2021001001")
    email_msg = EmailMessage(
        imap_uid="8", from_address="zhangsan@example.com", subject="test",
        processing_status=ProcessingStatus.pending,
    )
    db_session.add(email_msg)
    await db_session.flush()

    with patch("app.worker.processor.send_reply", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = False  # SMTP fails
        with patch("app.worker.processor.generate_rejection_reply", new_callable=AsyncMock) as mock_agent:
            mock_agent.return_value = "姓名不匹配。"
            result = await proc._process_submission(db_session, parsed, email_msg)
            await db_session.commit()

    assert result == SubmissionResult.rejected
    assert email_msg.processing_status == ProcessingStatus.reply_failed

    # Verify ReplyLog was written with failure status
    from app.models import ReplyLog
    reply_result = await db_session.execute(
        select(ReplyLog).where(ReplyLog.email_message_id == email_msg.id)
    )
    reply_log = reply_result.scalar_one_or_none()
    assert reply_log is not None
    assert reply_log.status == "failed"
    assert reply_log.error_message == "SMTP send failed"
