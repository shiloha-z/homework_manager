from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.auth import verify_admin_key
from app.database import get_db
from app.models import Course, Student, StudentClass
from app.schemas import StudentCreate, StudentImportRequest, StudentOut

router = APIRouter(prefix="/students", tags=["students"])


def _decode_csv(content: bytes) -> str:
    """Decode CSV content, trying UTF-8 first, then GBK/GB2312/GB18030."""
    for enc in ["utf-8-sig", "utf-8", "gb18030", "gbk", "gb2312", "latin-1"]:
        try:
            text = content.decode(enc)
            # Quick sanity: most Chinese CSVs have 2-byte chars that decode cleanly
            if enc.startswith("utf"):
                return text
            # For legacy encodings, verify by checking for common field separators
            if "\n" in text or "\r" in text:
                return text
        except (UnicodeDecodeError, LookupError):
            continue
    return content.decode("utf-8-sig", errors="replace")


@router.post("", response_model=StudentOut, status_code=201, dependencies=[Depends(verify_admin_key)])
async def create_student(data: StudentCreate, db: AsyncSession = Depends(get_db)):
    c = await db.execute(select(Course).where(Course.id == data.course_id))
    if c.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    if data.class_id is not None:
        cls = await db.execute(select(StudentClass).where(StudentClass.id == data.class_id))
        if cls.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Class not found")

    student = Student(
        student_id=data.student_id,
        name=data.name,
        email=data.email,
        course_id=data.course_id,
        class_id=data.class_id,
        group_number=data.group_number,
    )
    db.add(student)
    await db.commit()
    await db.refresh(student)
    return await _to_student_out(db, student)


@router.post("/import", status_code=201, dependencies=[Depends(verify_admin_key)])
async def import_students(data: StudentImportRequest, db: AsyncSession = Depends(get_db)):
    """Batch import students for a course. Auto-creates classes from class_name."""
    c = await db.execute(select(Course).where(Course.id == data.course_id))
    if c.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    # Batch: load existing IDs and classes upfront
    all_ids = [r.student_id for r in data.students]
    existing_result = await db.execute(
        select(Student.student_id).where(
            Student.course_id == data.course_id,
            Student.student_id.in_(all_ids),
        )
    )
    existing_ids = set(existing_result.scalars().all())

    class_names = list(set(r.class_name for r in data.students if r.class_name))
    cls_result = await db.execute(
        select(StudentClass).where(
            StudentClass.course_id == data.course_id,
            StudentClass.name.in_(class_names),
        )
    )
    class_map: dict[str, int] = {c.name: c.id for c in cls_result.scalars().all()}

    for name in class_names:
        if name not in class_map:
            cls = StudentClass(name=name, course_id=data.course_id)
            db.add(cls)
            await db.flush()
            class_map[name] = cls.id

    created = 0
    skipped = 0
    for row in data.students:
        if row.student_id in existing_ids:
            skipped += 1
            continue
        db.add(Student(
            student_id=row.student_id,
            name=row.name,
            email=row.email,
            course_id=data.course_id,
            class_id=class_map.get(row.class_name),
            group_number=row.group_number,
        ))
        created += 1

    await db.commit()
    return {"created": created, "skipped": skipped}


@router.post("/import-csv", status_code=201, dependencies=[Depends(verify_admin_key)])
async def import_students_csv(
    course_id: int = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Upload a CSV file to batch import students.

    CSV columns: student_id, name, email, class_name, group_number
    First row is treated as data unless it starts with 'student_id' (header skipped).
    Only student_id and name are required.
    """
    c = await db.execute(select(Course).where(Course.id == course_id))
    if c.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Course not found")

    content = await file.read()
    text = _decode_csv(content)

    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        raise HTTPException(status_code=400, detail="CSV file is empty")

    if rows[0] and rows[0][0].strip().lower().startswith("student_id"):
        rows = rows[1:]

    # Parse rows upfront
    parsed: list[dict] = []
    for row in rows:
        row = [c.strip() for c in row]
        if not row or not row[0] or not (len(row) > 1 and row[1]):
            continue
        parsed.append({
            "student_id": row[0],
            "name": row[1],
            "email": row[2] if len(row) > 2 else None,
            "class_name": row[3] if len(row) > 3 else None,
            "group_number": row[4] if len(row) > 4 else None,
        })

    if not parsed:
        raise HTTPException(status_code=400, detail="No valid rows in CSV")

    # Batch: load all existing student IDs
    all_ids = [p["student_id"] for p in parsed]
    existing_result = await db.execute(
        select(Student.student_id).where(
            Student.course_id == course_id,
            Student.student_id.in_(all_ids),
        )
    )
    existing_ids = set(existing_result.scalars().all())

    # Batch: load all existing classes
    class_names = list(set(p["class_name"] for p in parsed if p["class_name"]))
    cls_result = await db.execute(
        select(StudentClass).where(
            StudentClass.course_id == course_id,
            StudentClass.name.in_(class_names),
        )
    )
    class_map: dict[str, int] = {c.name: c.id for c in cls_result.scalars().all()}

    # Create missing classes
    for name in class_names:
        if name not in class_map:
            cls = StudentClass(name=name, course_id=course_id)
            db.add(cls)
            await db.flush()
            class_map[name] = cls.id

    # Batch insert new students
    created = 0
    skipped = 0
    for p in parsed:
        if p["student_id"] in existing_ids:
            skipped += 1
            continue
        db.add(Student(
            student_id=p["student_id"],
            name=p["name"],
            email=p["email"] or None,
            course_id=course_id,
            class_id=class_map.get(p["class_name"]),
            group_number=p["group_number"] or None,
        ))
        created += 1

    await db.commit()
    return {
        "created": created,
        "skipped": skipped,
        "errors": [],
    }


@router.get("", response_model=list[StudentOut])
async def list_students(
    course_id: int | None = None,
    class_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Student).options(selectinload(Student.student_class))
    if course_id is not None:
        stmt = stmt.where(Student.course_id == course_id)
    if class_id is not None:
        stmt = stmt.where(Student.class_id == class_id)
    stmt = stmt.order_by(Student.student_id)
    result = await db.execute(stmt)
    students = result.unique().scalars().all()
    return [_student_out(s) for s in students]


@router.delete("", status_code=200, dependencies=[Depends(verify_admin_key)])
async def delete_students(
    course_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Delete students. Requires course_id for safety."""
    if course_id is None:
        raise HTTPException(status_code=400, detail="course_id is required")
    result = await db.execute(select(Student).where(Student.course_id == course_id))
    students = result.scalars().all()
    for s in students:
        await db.delete(s)
    await db.commit()
    return {"deleted": len(students)}


@router.get("/{student_id}", response_model=StudentOut)
async def get_student(student_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Student)
        .where(Student.id == student_id)
        .options(selectinload(Student.student_class))
    )
    s = result.scalar_one_or_none()
    if s is None:
        raise HTTPException(status_code=404, detail="Student not found")
    return _student_out(s)


async def _to_student_out(db: AsyncSession, student: Student) -> StudentOut:
    """Refresh with class relationship loaded."""
    await db.refresh(student, ["student_class"])
    return _student_out(student)


def _student_out(s: Student) -> StudentOut:
    return StudentOut(
        id=s.id,
        student_id=s.student_id,
        name=s.name,
        email=s.email,
        course_id=s.course_id,
        class_id=s.class_id,
        class_name=s.student_class.name if s.student_class else None,
        group_number=s.group_number,
        created_at=s.created_at,
    )
