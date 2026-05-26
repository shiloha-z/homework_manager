from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.config import settings


@pytest.mark.asyncio
async def test_create_course_requires_admin_key(client: AsyncClient):
    resp = await client.post("/api/courses", json={"name": "Test", "code": "CS101"})
    assert resp.status_code == 422  # Missing required header


@pytest.mark.asyncio
async def test_create_and_list_courses(client: AsyncClient):
    headers = {"X-Admin-API-Key": settings.admin_api_key}
    resp = await client.post(
        "/api/courses",
        json={"name": "计算机科学导论", "code": "CS101", "description": "intro course"},
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "计算机科学导论"
    assert data["code"] == "CS101"

    # List
    resp = await client.get("/api/courses")
    assert resp.status_code == 200
    courses = resp.json()
    assert len(courses) == 1
    assert courses[0]["code"] == "CS101"


@pytest.mark.asyncio
async def test_get_course_not_found(client: AsyncClient):
    resp = await client.get("/api/courses/999")
    assert resp.status_code == 404
