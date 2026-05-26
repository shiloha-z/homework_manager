from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models import ReviewResult, Submission, SubmissionFile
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


@router.get("/files/{file_id}/download")
async def download_file(file_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SubmissionFile).where(SubmissionFile.id == file_id))
    sf = result.scalar_one_or_none()
    if sf is None:
        raise HTTPException(status_code=404, detail="File not found")

    path = Path(sf.stored_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="File not found on disk")

    return FileResponse(
        path=str(path),
        filename=sf.original_filename,
        media_type=sf.mime_type or "application/octet-stream",
    )
