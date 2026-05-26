from __future__ import annotations

import enum
import logging
from pathlib import Path

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    Assignment,
    EmailMessage,
    ProcessingStatus,
    ReplyLog,
    ReviewResult,
    Student,
    Submission,
    SubmissionFile,
    SubmissionRule,
    SubmissionStatus,
)
from app.utils import sanitize_attachment_filename, validate_stored_path
from app.worker.ai_agent import generate_acceptance_reply, generate_rejection_reply
from app.worker.email_parser import ParsedEmail, parse_raw_email
from app.worker.imap_client import IMAPClient
from app.worker.rule_checker import check_submission_rules
from app.worker.smtp_client import send_reply

logger = logging.getLogger(__name__)

_HW_KEYWORDS = ["作业", "homework", "hw", "提交", "submission", "assignment"]


class SubmissionResult(str, enum.Enum):
    accepted = "accepted"
    rejected = "rejected"
    duplicate = "duplicate"


class EmailProcessor:
    def __init__(self, db_session_factory):
        self._session_factory = db_session_factory
        self._imap = IMAPClient()

    async def connect(self) -> None:
        await self._imap.connect()

    async def disconnect(self) -> None:
        await self._imap.disconnect()

    async def run_once(self) -> dict[str, int]:
        stats = {"total": 0, "processed": 0, "failed": 0, "duplicate": 0, "skipped": 0,
                  "retried": 0}

        retried = await self._process_retry_queue()
        stats["retried"] = retried

        uids = await self._imap.fetch_unprocessed_uids()
        if not uids:
            return stats
        stats["total"] = len(uids)

        for i, uid in enumerate(uids):
            if i > 0 and i % 50 == 0:
                logger.info("Progress: %d/%d emails scanned...", i, len(uids))
            try:
                result = await self._process_uid(uid)
                stats[result] += 1
            except Exception:
                logger.exception("Unexpected error processing UID %s", uid)
                stats["failed"] += 1

        return stats

    async def _process_retry_queue(self) -> int:
        """Process messages marked retry_requested by the admin API."""
        async with self._session_factory() as db:
            result = await db.execute(
                select(EmailMessage).where(
                    EmailMessage.processing_status == ProcessingStatus.retry_requested
                ).limit(10)
            )
            messages = result.scalars().all()
            count = 0
            for email_msg in messages:
                try:
                    raw = await self._imap.fetch_message_by_uid(email_msg.imap_uid)
                    if raw is None:
                        email_msg.error_message = "Retry failed: message no longer on IMAP server"
                        email_msg.processing_status = ProcessingStatus.failed
                        continue

                    parsed = parse_raw_email(raw, email_msg.imap_uid)
                    email_msg.error_message = None
                    email_msg.processing_status = ProcessingStatus.pending

                    result = await self._process_submission(db, parsed, email_msg)

                    if result == SubmissionResult.accepted:
                        email_msg.processed = True
                        email_msg.processing_status = ProcessingStatus.processed
                    elif result == SubmissionResult.duplicate:
                        email_msg.processed = True
                        email_msg.processing_status = ProcessingStatus.duplicate
                    count += 1
                except Exception:
                    logger.exception("Error retrying email_message %s", email_msg.id)
                    email_msg.processing_status = ProcessingStatus.failed
            await db.commit()
            return count

    async def _process_uid(self, uid: str) -> str:
        """Process a single email by UID. Returns 'processed', 'failed', 'duplicate', or 'skipped'."""
        async with self._session_factory() as db:
            # Check if this UID was already processed
            existing = await db.execute(
                select(EmailMessage).where(EmailMessage.imap_uid == uid)
            )
            if existing.scalar_one_or_none():
                return "skipped"

            # Fetch raw message
            raw = await self._imap.fetch_message_by_uid(uid)
            if raw is None:
                logger.warning("Failed to fetch message for UID %s", uid)
                return "failed"

            parsed = parse_raw_email(raw, uid)

            # Skip non-homework emails by subject
            if not any(kw in parsed.subject.lower() for kw in _HW_KEYWORDS):
                await self._imap.mark_seen(uid)
                return "skipped"

            # Skip emails with invalid sender
            if not parsed.from_address or "@" not in parsed.from_address:
                email_msg_skip = EmailMessage(
                    imap_uid=uid,
                    message_id=parsed.message_id,
                    from_address=parsed.from_address,
                    subject=parsed.subject,
                    processed=True,
                    processing_status=ProcessingStatus.failed,
                    error_message="Invalid or missing from_address",
                )
                db.add(email_msg_skip)
                await db.commit()
                await self._imap.mark_seen(uid)
                return "skipped"

            # Check for duplicate by Message-ID
            if parsed.message_id:
                dup = await db.execute(
                    select(EmailMessage).where(EmailMessage.message_id == parsed.message_id)
                )
                if dup.scalar_one_or_none():
                    await self._save_duplicate_email(db, parsed)
                    await db.commit()
                    await self._imap.mark_seen(uid)
                    return "duplicate"

            # Save email message record
            email_msg = EmailMessage(
                imap_uid=uid,
                message_id=parsed.message_id,
                from_address=parsed.from_address,
                subject=parsed.subject,
                body_text=parsed.body_text,
                body_html=parsed.body_html,
                received_at=parsed.received_at,
                processed=False,
                processing_status=ProcessingStatus.pending,
            )
            db.add(email_msg)
            await db.flush()

            result = await self._process_submission(db, parsed, email_msg)

            if result == SubmissionResult.accepted:
                email_msg.processed = True
                email_msg.processing_status = ProcessingStatus.processed
            elif result == SubmissionResult.duplicate:
                email_msg.processed = True
                email_msg.processing_status = ProcessingStatus.duplicate
            else:
                # rejected — keep as failed if reply was sent successfully,
                # otherwise mark as reply_failed
                pass  # status already set by _send_rejection or _process_submission

            await db.commit()
            await self._imap.mark_seen(uid)

            if result == SubmissionResult.accepted:
                return "processed"
            elif result == SubmissionResult.duplicate:
                return "duplicate"
            else:
                return "failed"

    async def _process_submission(
        self,
        db: AsyncSession,
        parsed: ParsedEmail,
        email_msg: EmailMessage,
    ) -> SubmissionResult:
        """Process a submission from a parsed email."""

        # ── Global identity check (hard rule, before any DB lookups) ──
        if not parsed.student_name and not parsed.student_id:
            email_msg.error_message = "邮件中未找到姓名和学号"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "身份信息缺失",
                ["邮件正文或主题中必须包含姓名和学号，当前两项均未找到。"],
            )
            return SubmissionResult.rejected

        if not parsed.student_name:
            email_msg.error_message = "邮件中未找到学生姓名"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "缺少姓名",
                ["邮件正文或主题中未找到姓名。请注明姓名（如：姓名：张三）。"],
            )
            return SubmissionResult.rejected

        if not parsed.student_id:
            email_msg.error_message = "邮件中未找到学号"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "缺少学号",
                ["邮件正文或主题中未找到学号。请注明学号（8-12位数字）。"],
            )
            return SubmissionResult.rejected

        # ── Match student ──
        student = await self._match_student(db, parsed)
        if student is None:
            email_msg.error_message = f"无法匹配学生：学号={parsed.student_id}，发件人={parsed.from_address}"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "无法匹配学生",
                [f"学号 '{parsed.student_id}' 在系统中未找到。请确认学号是否正确。"],
            )
            return SubmissionResult.rejected

        # ── Validate name matches student record ──
        if parsed.student_name != student.name:
            email_msg.error_message = (
                f"姓名不匹配：邮件中姓名为'{parsed.student_name}'，"
                f"学号{student.student_id}对应的姓名为'{student.name}'"
            )
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "姓名不匹配",
                [
                    f"邮件中姓名为'{parsed.student_name}'，"
                    f"但学号{student.student_id}在系统中对应的姓名为'{student.name}'。"
                    f"请确认姓名和学号是否正确。",
                ],
            )
            return SubmissionResult.rejected

        # ── Match assignment ──
        match_result = await self._match_assignment(db, parsed, student.course_id)
        if match_result is None:
            email_msg.error_message = f"无法匹配作业：主题={parsed.subject}"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "无法匹配作业",
                ["邮件主题中未找到可匹配的作业标识。请在主题中注明作业名称或编号。"],
            )
            return SubmissionResult.rejected

        if isinstance(match_result, list):
            # Multiple matches — ambiguous
            titles = ", ".join(a.title for a in match_result)
            email_msg.error_message = f"作业匹配歧义：主题匹配到多个作业 [{titles}]"
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(
                db, email_msg, parsed, "作业匹配不明确",
                [
                    f"邮件主题匹配到多个作业：{titles}。"
                    f"请在邮件主题中注明更明确的作业名称或编号。",
                ],
            )
            return SubmissionResult.rejected

        assignment = match_result

        # ── Load rules ──
        rule_result = await db.execute(
            select(SubmissionRule).where(SubmissionRule.assignment_id == assignment.id)
        )
        rules = rule_result.scalar_one_or_none()

        # ── Rule checks ──
        check_results = check_submission_rules(parsed, rules, assignment.title) if rules else None
        if check_results and not check_results.all_passed:
            failure_details = [r.detail for r in check_results.failures]
            email_msg.error_message = "; ".join(failure_details)
            email_msg.processing_status = ProcessingStatus.failed
            await self._send_rejection(db, email_msg, parsed, assignment.title, failure_details)
            return SubmissionResult.rejected

        # ── Duplicate check ──
        is_dup = await self._check_duplicate_submission(db, parsed, assignment.id, student.id)
        if is_dup:
            email_msg.error_message = "重复提交：相同作业已提交过相同文件"
            email_msg.processing_status = ProcessingStatus.duplicate
            # Duplicate: don't auto-reply, just record
            return SubmissionResult.duplicate

        # ── All checks passed — save submission as approved ──
        from datetime import datetime, timezone

        is_late = False
        if rules and rules.deadline:
            deadline = rules.deadline
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            is_late = datetime.now(timezone.utc) > deadline

        submission = Submission(
            assignment_id=assignment.id,
            student_id=student.id,
            email_message_id=email_msg.id,
            is_late=is_late,
            status=SubmissionStatus.approved,
        )
        db.add(submission)
        await db.flush()

        # Save review results
        if check_results:
            for cr in check_results.results:
                db.add(ReviewResult(
                    submission_id=submission.id,
                    rule_name=cr.rule_name,
                    passed=cr.passed,
                    detail=cr.detail,
                ))

        # Save files with sanitized paths
        upload_base = Path(settings.upload_dir).resolve()
        sub_dir = upload_base / str(assignment.id) / str(student.id) / str(submission.id)
        sub_dir.mkdir(parents=True, exist_ok=True)

        for att in parsed.attachments:
            safe_name = sanitize_attachment_filename(att.filename, att.content_hash)
            file_path = (sub_dir / safe_name).resolve()

            # Validate path is within upload_base
            if not validate_stored_path(file_path, upload_base):
                logger.error(
                    "Path traversal attempt: %s resolves outside upload_dir", att.filename
                )
                email_msg.error_message = f"附件路径不安全：{att.filename}"
                email_msg.processing_status = ProcessingStatus.failed
                return SubmissionResult.rejected

            file_path.write_bytes(att.content)
            db.add(SubmissionFile(
                submission_id=submission.id,
                original_filename=att.filename,
                stored_path=str(file_path),
                file_size_bytes=att.size_bytes,
                mime_type=att.mime_type,
                file_hash=att.content_hash,
            ))

        logger.info("Submission ACCEPTED: student=%s assignment=%s files=%d",
                    student.name, assignment.title, len(parsed.attachments))

        # Send acceptance confirmation
        file_names = [att.filename for att in parsed.attachments]
        accept_body = await generate_acceptance_reply(
            assignment_title=assignment.title,
            student_name=student.name,
            student_id=student.student_id,
            files=file_names,
        )
        accept_subject = f"Re: {parsed.subject}" if not parsed.subject.startswith("Re:") else parsed.subject
        sent_ok = await send_reply(
            to_address=parsed.from_address,
            subject=accept_subject,
            body_text=accept_body,
        )
        if sent_ok:
            db.add(ReplyLog(
                email_message_id=email_msg.id,
                submission_id=submission.id,
                to_address=parsed.from_address,
                subject=accept_subject,
                body=accept_body,
                status="sent",
            ))
        else:
            db.add(ReplyLog(
                email_message_id=email_msg.id,
                submission_id=submission.id,
                to_address=parsed.from_address,
                subject=accept_subject,
                body=accept_body,
                status="failed",
                error_message="SMTP send failed",
            ))

        return SubmissionResult.accepted

    # ── Helpers ──

    async def _match_student(self, db: AsyncSession, parsed: ParsedEmail) -> Student | None:
        if not parsed.student_id:
            return None
        result = await db.execute(
            select(Student).where(Student.student_id == parsed.student_id)
        )
        return result.scalar_one_or_none()

    async def _match_assignment(
        self, db: AsyncSession, parsed: ParsedEmail, course_id: int
    ) -> Assignment | list[Assignment] | None:
        """Match an assignment from email subject.

        Returns:
            Assignment — unique match
            list[Assignment] — multiple matches (ambiguous)
            None — no match
        """
        keyword = parsed.assignment_keyword
        matches: list[Assignment] = []

        if keyword:
            result = await db.execute(
                select(Assignment).where(
                    Assignment.course_id == course_id,
                    Assignment.title.ilike(f"%{keyword}%"),
                )
            )
            matches = list(result.scalars().all())
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                return matches

        # Fallback: match subject against assignment titles
        result = await db.execute(
            select(Assignment).where(Assignment.course_id == course_id)
        )
        all_assignments = result.scalars().all()
        title_matches = [a for a in all_assignments if a.title.lower() in parsed.subject.lower()]

        if len(title_matches) == 1:
            return title_matches[0]
        if len(title_matches) > 1:
            return title_matches

        return None

    async def _check_duplicate_submission(
        self, db: AsyncSession, parsed: ParsedEmail, assignment_id: int, student_id: int
    ) -> bool:
        for att in parsed.attachments:
            result = await db.execute(
                select(SubmissionFile)
                .join(Submission, SubmissionFile.submission_id == Submission.id)
                .where(
                    and_(
                        Submission.assignment_id == assignment_id,
                        Submission.student_id == student_id,
                        SubmissionFile.file_hash == att.content_hash,
                    )
                )
            )
            if result.scalar_one_or_none():
                return True
        return False

    async def _save_duplicate_email(self, db: AsyncSession, parsed: ParsedEmail) -> None:
        dup_msg = EmailMessage(
            imap_uid=parsed.imap_uid,
            message_id=parsed.message_id,
            from_address=parsed.from_address,
            subject=parsed.subject,
            body_text=parsed.body_text,
            body_html=parsed.body_html,
            received_at=parsed.received_at,
            processed=True,
            processing_status=ProcessingStatus.duplicate,
            error_message="Duplicate Message-ID",
        )
        db.add(dup_msg)

    async def _send_rejection(
        self,
        db: AsyncSession,
        email_msg: EmailMessage,
        parsed: ParsedEmail,
        assignment_title: str,
        failures: list[str],
    ) -> None:
        """Generate and send a rejection reply. Updates email_msg status on SMTP failure."""
        if not parsed.from_address or "@" not in parsed.from_address:
            logger.warning("Skipping reply: invalid from_address '%s'", parsed.from_address)
            email_msg.processing_status = ProcessingStatus.failed
            if not email_msg.error_message:
                email_msg.error_message = "无法发送回信：发件人地址无效"
            return
        student_name = parsed.student_name or "同学"
        student_id = parsed.student_id or "未知"

        reply_body = await generate_rejection_reply(
            assignment_title=assignment_title,
            student_name=student_name,
            student_id=student_id,
            failures=failures,
        )

        reply_subject = (
            f"Re: {parsed.subject}" if not parsed.subject.startswith("Re:") else parsed.subject
        )

        sent_ok = await send_reply(
            to_address=parsed.from_address,
            subject=reply_subject,
            body_text=reply_body,
        )

        if sent_ok:
            db.add(ReplyLog(
                email_message_id=email_msg.id,
                to_address=parsed.from_address,
                subject=reply_subject,
                body=reply_body,
                status="sent",
            ))
        else:
            # SMTP failed — record the failure
            db.add(ReplyLog(
                email_message_id=email_msg.id,
                to_address=parsed.from_address,
                subject=reply_subject,
                body=reply_body,
                status="failed",
                error_message="SMTP send failed",
            ))
            if email_msg.processing_status != ProcessingStatus.duplicate:
                email_msg.processing_status = ProcessingStatus.reply_failed
            smtp_note = "；回信发送失败（SMTP error）"
            if email_msg.error_message:
                email_msg.error_message += smtp_note
            else:
                email_msg.error_message = "回信发送失败（SMTP error）"

    async def retry_message(self, email_message_id: int) -> tuple[bool, str]:
        """Retry processing a previously failed email message."""
        async with self._session_factory() as db:
            result = await db.execute(
                select(EmailMessage).where(EmailMessage.id == email_message_id)
            )
            email_msg = result.scalar_one_or_none()
            if email_msg is None:
                return False, "Email message not found"
            if email_msg.processing_status == ProcessingStatus.processed:
                return False, "Email already processed successfully"

            raw = await self._imap.fetch_message_by_uid(email_msg.imap_uid)
            if raw is None:
                return False, "Failed to re-fetch message from IMAP server"

            parsed = parse_raw_email(raw, email_msg.imap_uid)
            email_msg.error_message = None
            email_msg.processing_status = ProcessingStatus.pending

            result = await self._process_submission(db, parsed, email_msg)

            if result == SubmissionResult.accepted:
                email_msg.processed = True
                email_msg.processing_status = ProcessingStatus.processed
            elif result == SubmissionResult.duplicate:
                email_msg.processed = True
                email_msg.processing_status = ProcessingStatus.duplicate
            else:
                email_msg.processed = True
                # status already set by _process_submission or _send_rejection

            await db.commit()
            return result == SubmissionResult.accepted, (
                "Reprocessed successfully" if result == SubmissionResult.accepted
                else f"Failed: {email_msg.error_message}"
            )
