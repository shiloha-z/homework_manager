from __future__ import annotations

from fastapi import Header, HTTPException

from app.config import settings


async def verify_admin_key(x_admin_api_key: str = Header(...)) -> None:
    """Verify the admin API key header."""
    if x_admin_api_key != settings.admin_api_key:
        raise HTTPException(status_code=403, detail="Invalid admin API key")
