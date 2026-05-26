from __future__ import annotations

import datetime

import pytest
from httpx import AsyncClient

ADMIN_HEADERS = {"X-Admin-API-Key": "change-me-to-a-secure-random-string"}

async def _create_course(client: AsyncClient) -> int:
    resp = await client.post(
        "/api/courses",
        json={"name": "Test Course", "code": "CS101"},
        headers=ADMIN_HEADERS,
    )
    return resp.json()["id"]


@pytest.mark.asyncio
async def test_create_assignment(client: AsyncClient):
    course_id = await _create_course(client)
    resp = await client.post(
        "/api/assignments",
        json={"title": "第一次作业", "description": "第一章课后习题", "course_id": course_id},
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "第一次作业"
    assert data["course_id"] == course_id


@pytest.mark.asyncio
async def test_list_assignments_by_course(client: AsyncClient):
    course_id = await _create_course(client)
    await client.post(
        "/api/assignments",
        json={"title": "作业1", "course_id": course_id},
        headers=ADMIN_HEADERS,
    )
    await client.post(
        "/api/assignments",
        json={"title": "作业2", "course_id": course_id},
        headers=ADMIN_HEADERS,
    )

    resp = await client.get(f"/api/assignments?course_id={course_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2


@pytest.mark.asyncio
async def test_set_and_get_rules(client: AsyncClient):
    course_id = await _create_course(client)
    resp = await client.post(
        "/api/assignments",
        json={"title": "作业1", "course_id": course_id},
        headers=ADMIN_HEADERS,
    )
    assignment_id = resp.json()["id"]

    deadline = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)).isoformat()

    # Set rules
    resp = await client.post(
        f"/api/assignments/{assignment_id}/rules",
        json={
            "allowed_extensions": ["pdf", "docx", "zip"],
            "max_file_size_bytes": 10485760,
            "min_files": 1,
            "max_files": 3,
            "filename_pattern": r"\w+_\d+_作业1\.\w+",
            "deadline": deadline,
            "allow_late": False,
        },
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    rules = resp.json()
    assert rules["allowed_extensions"] == ["pdf", "docx", "zip"]
    assert rules["min_files"] == 1
    assert rules["allow_late"] is False

    # Get rules
    resp = await client.get(f"/api/assignments/{assignment_id}/rules")
    assert resp.status_code == 200
    rules = resp.json()
    assert rules["max_files"] == 3

    # Update rules
    resp = await client.post(
        f"/api/assignments/{assignment_id}/rules",
        json={"allow_late": True},
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    rules = resp.json()
    assert rules["allow_late"] is True
    # Previous values preserved
    assert rules["allowed_extensions"] == ["pdf", "docx", "zip"]


@pytest.mark.asyncio
async def test_rules_not_found(client: AsyncClient):
    resp = await client.get("/api/assignments/999/rules")
    assert resp.status_code == 404
