from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    database_url: str = "postgresql+asyncpg://homework:homework@localhost:5432/homework_manager"
    database_url_sync: str = "postgresql+psycopg2://homework:homework@localhost:5432/homework_manager"

    # IMAP
    imap_host: str = "imap.example.com"
    imap_port: int = 993
    imap_username: str = "homework@example.com"
    imap_password: str = ""

    # SMTP
    smtp_host: str = "smtp.example.com"
    smtp_port: int = 587
    smtp_username: str = "homework@example.com"
    smtp_password: str = ""
    smtp_use_tls: bool = True

    # Worker
    poll_interval_seconds: int = 60
    mark_seen_on_process: bool = True

    # AI Agent (OpenAI-compatible)
    agent_api_key: str = ""
    agent_base_url: str = "https://api.deepseek.com/v1"
    agent_model: str = "deepseek-chat"

    # Admin API
    admin_api_key: str = "change-me-to-a-secure-random-string"

    # Upload
    upload_dir: str = "./uploads"
    max_attachment_size_mb: int = 20

    @property
    def max_attachment_size_bytes(self) -> int:
        return self.max_attachment_size_mb * 1024 * 1024

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
