from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import verify_admin_key
from app.database import get_db
from app.models import Assignment, SubmissionRule
from app.schemas import AssignmentCreate, AssignmentOut, SubmissionRuleOut, SubmissionRuleSet

router = APIRouter(prefix="/assignments", tags=["assignments"])


@router.post("", response_model=AssignmentOut, status_code=201, dependencies=[Depends(verify_admin_key)])
async def create_assignment(data: AssignmentCreate, db: AsyncSession = Depends(get_db)):
    assignment = Assignment(
        title=data.title, description=data.description, course_id=data.course_id
    )
    db.add(assignment)
    await db.commit()
    await db.refresh(assignment)
    return assignment


@router.get("", response_model=list[AssignmentOut])
async def list_assignments(
    course_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Assignment)
    if course_id is not None:
        stmt = stmt.where(Assignment.course_id == course_id)
    stmt = stmt.order_by(Assignment.created_at.desc())
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{assignment_id}", response_model=AssignmentOut)
async def get_assignment(assignment_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Assignment).where(Assignment.id == assignment_id))
    a = result.scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return a


# ── Rules ──
@router.post(
    "/{assignment_id}/rules",
    response_model=SubmissionRuleOut,
    status_code=201,
    dependencies=[Depends(verify_admin_key)],
)
async def set_rules(
    assignment_id: int,
    data: SubmissionRuleSet,
    db: AsyncSession = Depends(get_db),
):
    # Check assignment exists
    result = await db.execute(select(Assignment).where(Assignment.id == assignment_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Assignment not found")

    # Upsert rules
    existing = await db.execute(
        select(SubmissionRule).where(SubmissionRule.assignment_id == assignment_id)
    )
    rule = existing.scalar_one_or_none()
    if rule:
        for key, val in data.model_dump(exclude_unset=True).items():
            setattr(rule, key, val)
    else:
        rule = SubmissionRule(assignment_id=assignment_id, **data.model_dump())
        db.add(rule)

    await db.commit()
    await db.refresh(rule)
    return rule


@router.get("/{assignment_id}/rules", response_model=SubmissionRuleOut)
async def get_rules(assignment_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(SubmissionRule).where(SubmissionRule.assignment_id == assignment_id)
    )
    rule = result.scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Rules not found for this assignment")
    return rule


@router.delete("/{assignment_id}", status_code=200, dependencies=[Depends(verify_admin_key)])
async def delete_assignment(assignment_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Assignment).where(Assignment.id == assignment_id))
    a = result.scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    await db.delete(a)
    await db.commit()
    return {"deleted": True}
