from __future__ import annotations

from fastapi import APIRouter

from app.api.courses import router as courses_router
from app.api.assignments import router as assignments_router
from app.api.students import router as students_router
from app.api.submissions import router as submissions_router
from app.api.admin import router as admin_router

api_router = APIRouter()
api_router.include_router(courses_router)
api_router.include_router(assignments_router)
api_router.include_router(students_router)
api_router.include_router(submissions_router)
api_router.include_router(admin_router)
