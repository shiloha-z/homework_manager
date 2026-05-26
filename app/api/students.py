from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import verify_admin_key
from app.database import get_db
from app.models import Course, Student
from app.schemas import StudentCreate, StudentImportRequest, StudentOut

router = APIRouter(prefix="/students", tags=["students"])


@router.post("", response_model=StudentOut, status_code=201, dependencies=[Depends(verify_admin_key)])
async def create_student(data: StudentCreate, db: AsyncSession = Depends(get_db)):
    # Verify course exists
    c = await db.execute(select(Course).where(Course.id == data.course_id))
    if c.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    student = Student(
        student_id=data.student_id,
        name=data.name,
        email=data.email,
        course_id=data.course_id,
    )
    db.add(student)
    await db.commit()
    await db.refresh(student)
    return student


@router.post("/import", status_code=201, dependencies=[Depends(verify_admin_key)])
async def import_students(data: StudentImportRequest, db: AsyncSession = Depends(get_db)):
    """Batch import students for a course."""
    # Verify course exists
    c = await db.execute(select(Course).where(Course.id == data.course_id))
    if c.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    created = 0
    skipped = 0
    for row in data.students:
        existing = await db.execute(
            select(Student).where(
                Student.student_id == row.student_id,
                Student.course_id == data.course_id,
            )
        )
        if existing.scalar_one_or_none():
            skipped += 1
            continue
        db.add(Student(
            student_id=row.student_id,
            name=row.name,
            email=row.email,
            course_id=data.course_id,
        ))
        created += 1

    await db.commit()
    return {"created": created, "skipped": skipped}


@router.get("", response_model=list[StudentOut])
async def list_students(
    course_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Student)
    if course_id is not None:
        stmt = stmt.where(Student.course_id == course_id)
    stmt = stmt.order_by(Student.student_id)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{student_id}", response_model=StudentOut)
async def get_student(student_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Student).where(Student.id == student_id))
    s = result.scalar_one_or_none()
    if s is None:
        raise HTTPException(status_code=404, detail="Student not found")
    return s
