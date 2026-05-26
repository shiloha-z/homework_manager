from __future__ import annotations

import datetime

import pytest

from app.models import SubmissionRule
from app.worker.email_parser import ParsedAttachment, ParsedEmail
from app.worker.rule_checker import check_submission_rules


def _make_parsed_email(
    student_name: str | None = "张三",
    student_id: str | None = "2021001001",
    attachments: list[ParsedAttachment] | None = None,
) -> ParsedEmail:
    if attachments is None:
        atts = [
            ParsedAttachment(
                filename="report.pdf",
                content=b"%PDF-1.4 test",
                mime_type="application/pdf",
                size_bytes=1024,
            )
        ]
    else:
        atts = attachments
    return ParsedEmail(
        message_id="<test@test.com>",
        from_address="student@test.com",
        subject="作业1 张三 2021001001",
        body_text="姓名：张三\n学号：2021001001",
        body_html=None,
        received_at=datetime.datetime(2025, 5, 26, 10, 0, 0, tzinfo=datetime.timezone.utc),
        imap_uid="1",
        student_name=student_name,
        student_id=student_id,
        assignment_keyword="1",
        attachments=atts,
    )


def _make_rules(**overrides) -> SubmissionRule:
    defaults = {
        "id": 1,
        "assignment_id": 1,
        "allowed_extensions": ["pdf", "docx"],
        "max_file_size_bytes": 10 * 1024 * 1024,
        "min_files": 1,
        "max_files": 3,
        "filename_pattern": None,
        "deadline": None,
        "allow_late": False,
    }
    defaults.update(overrides)
    return SubmissionRule(**defaults)


class TestStudentIdentity:
    def test_both_present(self):
        parsed = _make_parsed_email()
        rules = _make_rules()
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed

    def test_missing_name(self):
        parsed = _make_parsed_email(student_name=None)
        rules = _make_rules()
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("姓名" in r.detail for r in results.failures)

    def test_missing_student_id(self):
        parsed = _make_parsed_email(student_id=None)
        rules = _make_rules()
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("学号" in r.detail for r in results.failures)

    def test_both_missing(self):
        parsed = _make_parsed_email(student_name=None, student_id=None)
        rules = _make_rules()
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("姓名和学号" in r.detail for r in results.failures)


class TestDeadline:
    def test_before_deadline(self):
        parsed = _make_parsed_email()
        future = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)
        rules = _make_rules(deadline=future)
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed

    def test_after_deadline_no_late(self):
        parsed = _make_parsed_email()
        past = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
        rules = _make_rules(deadline=past, allow_late=False)
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("超期" in r.detail for r in results.failures)

    def test_after_deadline_allow_late(self):
        parsed = _make_parsed_email()
        past = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
        rules = _make_rules(deadline=past, allow_late=True)
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed


class TestFileCount:
    def test_too_few_files(self):
        parsed = _make_parsed_email(attachments=[])
        rules = _make_rules(min_files=1)
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("数量不足" in r.detail for r in results.failures)

    def test_too_many_files(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment(f"file{i}.pdf", b"test", "application/pdf", 100)
            for i in range(5)
        ])
        rules = _make_rules(max_files=3)
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("超出限制" in r.detail for r in results.failures)

    def test_correct_count(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment("a.pdf", b"a", "application/pdf", 100),
            ParsedAttachment("b.pdf", b"b", "application/pdf", 100),
        ])
        rules = _make_rules(min_files=1, max_files=3)
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed


class TestFileType:
    def test_allowed_extension(self):
        parsed = _make_parsed_email()
        rules = _make_rules(allowed_extensions=["pdf", "docx"])
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed

    def test_disallowed_extension(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment("virus.exe", b"evil", "application/x-msdownload", 100)
        ])
        rules = _make_rules(allowed_extensions=["pdf", "docx"])
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any(".exe" in r.detail for r in results.failures)


class TestFileSize:
    def test_under_limit(self):
        parsed = _make_parsed_email()
        rules = _make_rules(max_file_size_bytes=10 * 1024 * 1024)
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed

    def test_over_limit(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment("big.pdf", b"x" * 100, "application/pdf", 100 * 1024 * 1024)
        ])
        rules = _make_rules(max_file_size_bytes=5 * 1024 * 1024)
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("超过限制" in r.detail for r in results.failures)


class TestFilenamePattern:
    def test_matching_pattern(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment("张三_2021001001_作业1.pdf", b"test", "application/pdf", 100)
        ])
        rules = _make_rules(filename_pattern=r"张三_\d+_作业1\.pdf")
        results = check_submission_rules(parsed, rules, "作业1")
        assert results.all_passed

    def test_non_matching_pattern(self):
        parsed = _make_parsed_email(attachments=[
            ParsedAttachment("wrong_name.pdf", b"test", "application/pdf", 100)
        ])
        rules = _make_rules(filename_pattern=r"张三_\d+_作业1\.pdf")
        results = check_submission_rules(parsed, rules, "作业1")
        assert not results.all_passed
        assert any("命名规则" in r.detail for r in results.failures)
