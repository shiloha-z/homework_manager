from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import verify_admin_key
from app.database import get_db
from app.models import Course, StudentClass
from app.schemas import ClassCreate, ClassOut, CourseCreate, CourseOut

router = APIRouter(prefix="/courses", tags=["courses"])


@router.post("", response_model=CourseOut, status_code=201, dependencies=[Depends(verify_admin_key)])
async def create_course(data: CourseCreate, db: AsyncSession = Depends(get_db)):
    course = Course(name=data.name, code=data.code, description=data.description)
    db.add(course)
    await db.commit()
    await db.refresh(course)
    return course


@router.get("", response_model=list[CourseOut])
async def list_courses(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Course).order_by(Course.created_at.desc()))
    return result.scalars().all()


@router.get("/{course_id}", response_model=CourseOut)
async def get_course(course_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return course


# ── Classes (sub-resource of course) ──

@router.post(
    "/{course_id}/classes",
    response_model=ClassOut,
    status_code=201,
    dependencies=[Depends(verify_admin_key)],
)
async def create_class(course_id: int, data: ClassCreate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Course).where(Course.id == course_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    cls = StudentClass(name=data.name, course_id=course_id)
    db.add(cls)
    await db.commit()
    await db.refresh(cls)
    return cls


@router.get("/{course_id}/classes", response_model=list[ClassOut])
async def list_classes(course_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(StudentClass)
        .where(StudentClass.course_id == course_id)
        .order_by(StudentClass.name)
    )
    return result.scalars().all()


@router.delete("/{course_id}", status_code=200, dependencies=[Depends(verify_admin_key)])
async def delete_course(course_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    await db.delete(course)
    await db.commit()
    return {"deleted": True}


@router.delete("/{course_id}/classes/{class_id}", status_code=200, dependencies=[Depends(verify_admin_key)])
async def delete_class(course_id: int, class_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(StudentClass).where(StudentClass.id == class_id, StudentClass.course_id == course_id)
    )
    cls = result.scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=404, detail="Class not found")
    await db.delete(cls)
    await db.commit()
    return {"deleted": True}
