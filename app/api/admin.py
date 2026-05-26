from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import verify_admin_key
from app.database import get_db
from app.models import EmailMessage, ProcessingStatus, ReplyLog
from app.schemas import (
    EmailMessageOut,
    ReplyLogOut,
    RetryRequest,
    RetryResponse,
)

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(verify_admin_key)])


@router.get("/email-messages", response_model=list[EmailMessageOut])
async def list_email_messages(
    processing_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(EmailMessage)
    if processing_status:
        stmt = stmt.where(EmailMessage.processing_status == processing_status)
    stmt = stmt.order_by(EmailMessage.created_at.desc()).offset(offset).limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/reply-logs", response_model=list[ReplyLogOut])
async def list_reply_logs(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ReplyLog).order_by(ReplyLog.sent_at.desc()).offset(offset).limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.post("/retry", response_model=RetryResponse)
async def retry_message(
    data: RetryRequest,
    db: AsyncSession = Depends(get_db),
):
    # Retry requires a live IMAP connection and a proper session factory.
    # The API process does not hold an IMAP connection — this must be
    # handled by the worker. Mark the message for retry so the worker
    # picks it up on the next poll cycle.
    result = await db.execute(
        select(EmailMessage).where(EmailMessage.id == data.email_message_id)
    )
    email_msg = result.scalar_one_or_none()
    if email_msg is None:
        raise HTTPException(status_code=404, detail="Email message not found")

    email_msg.processing_status = ProcessingStatus.retry_requested
    email_msg.processed = False
    await db.commit()

    return JSONResponse(
        status_code=202,
        content={
            "email_message_id": data.email_message_id,
            "success": True,
            "detail": "Marked for retry. The worker will process it on the next poll cycle.",
        },
    )


@router.get("/stats")
async def get_stats(db: AsyncSession = Depends(get_db)):
    """Get overall system statistics."""
    from app.models import Course, Student, Assignment, Submission

    courses = (await db.execute(select(Course))).scalars().all()
    students = (await db.execute(select(Student))).scalars().all()
    assignments = (await db.execute(select(Assignment))).scalars().all()
    submissions = (await db.execute(select(Submission))).scalars().all()

    emails = (await db.execute(select(EmailMessage))).scalars().all()

    return {
        "courses": len(courses),
        "students": len(students),
        "assignments": len(assignments),
        "submissions_total": len(submissions),
        "submissions_approved": sum(1 for s in submissions if s.status == "approved"),
        "submissions_rejected": sum(1 for s in submissions if s.status == "rejected"),
        "submissions_pending": sum(1 for s in submissions if s.status == "pending"),
        "emails_total": len(emails),
        "emails_processed": sum(1 for e in emails if e.processing_status == ProcessingStatus.processed),
        "emails_failed": sum(1 for e in emails if e.processing_status == ProcessingStatus.failed),
    }
