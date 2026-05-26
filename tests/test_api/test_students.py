from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.config import settings

ADMIN_HEADERS = {"X-Admin-API-Key": "change-me-to-a-secure-random-string"}

async def _create_course(client: AsyncClient) -> int:
    resp = await client.post(
        "/api/courses",
        json={"name": "Test Course", "code": "CS101"},
        headers=ADMIN_HEADERS,
    )
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_create_student(client: AsyncClient):
    course_id = await _create_course(client)
    resp = await client.post(
        "/api/students",
        json={
            "student_id": "2021001001",
            "name": "张三",
            "email": "zhangsan@example.com",
            "course_id": course_id,
        },
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["student_id"] == "2021001001"
    assert data["name"] == "张三"


@pytest.mark.asyncio
async def test_create_student_invalid_course(client: AsyncClient):
    resp = await client.post(
        "/api/students",
        json={"student_id": "2021001001", "name": "张三", "course_id": 999},
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_import_students(client: AsyncClient):
    course_id = await _create_course(client)
    resp = await client.post(
        "/api/students/import",
        json={
            "course_id": course_id,
            "students": [
                {"student_id": "2021001001", "name": "张三"},
                {"student_id": "2021001002", "name": "李四"},
                {"student_id": "2021001003", "name": "王五"},
            ],
        },
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["created"] == 3
    assert data["skipped"] == 0

    # Import again - should skip duplicates
    resp = await client.post(
        "/api/students/import",
        json={
            "course_id": course_id,
            "students": [
                {"student_id": "2021001001", "name": "张三"},
                {"student_id": "2021001004", "name": "赵六"},
            ],
        },
        headers=ADMIN_HEADERS,
    )
    data = resp.json()
    assert data["created"] == 1
    assert data["skipped"] == 1


@pytest.mark.asyncio
async def test_list_students_by_course(client: AsyncClient):
    course_id = await _create_course(client)
    # Import students
    await client.post(
        "/api/students/import",
        json={
            "course_id": course_id,
            "students": [
                {"student_id": "001", "name": "A"},
                {"student_id": "002", "name": "B"},
            ],
        },
        headers=ADMIN_HEADERS,
    )

    resp = await client.get(f"/api/students?course_id={course_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
