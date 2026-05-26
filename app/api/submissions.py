from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models import Submission, SubmissionFile, ReviewResult
from app.schemas import SubmissionListOut, SubmissionOut

router = APIRouter(prefix="/submissions", tags=["submissions"])


@router.get("", response_model=SubmissionListOut)
async def list_submissions(
    assignment_id: int | None = None,
    student_id: int | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Submission).options(
        selectinload(Submission.files),
        selectinload(Submission.review_results),
    )
    if assignment_id is not None:
        stmt = stmt.where(Submission.assignment_id == assignment_id)
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    if status is not None:
        stmt = stmt.where(Submission.status == status)

    # Count
    count_stmt = select(Submission)
    if assignment_id is not None:
        count_stmt = count_stmt.where(Submission.assignment_id == assignment_id)
    if student_id is not None:
        count_stmt = count_stmt.where(Submission.student_id == student_id)
    if status is not None:
        count_stmt = count_stmt.where(Submission.status == status)
    total_result = await db.execute(count_stmt)
    total = len(total_result.scalars().all())

    stmt = stmt.order_by(Submission.submitted_at.desc()).offset(offset).limit(limit)
    result = await db.execute(stmt)
    submissions = result.unique().scalars().all()

    return SubmissionListOut(
        items=[SubmissionOut.model_validate(s) for s in submissions],
        total=total,
    )


@router.get("/{submission_id}", response_model=SubmissionOut)
async def get_submission(submission_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Submission)
        .where(Submission.id == submission_id)
        .options(
            selectinload(Submission.files),
            selectinload(Submission.review_results),
        )
    )
    sub = result.scalar_one_or_none()
    if sub is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    return SubmissionOut.model_validate(sub)
