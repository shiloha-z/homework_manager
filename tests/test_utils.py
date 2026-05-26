from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.utils import sanitize_attachment_filename, validate_stored_path


def _hash(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


class TestSanitizeAttachmentFilename:
    def test_normal_filename(self):
        h = _hash("test")
        result = sanitize_attachment_filename("report.pdf", h)
        assert result == f"{h[:12]}_report.pdf"

    def test_path_traversal_dot_dot(self):
        h = _hash("evil")
        result = sanitize_attachment_filename("../../../etc/passwd", h)
        assert ".." not in result
        assert result == f"{h[:12]}_passwd"

    def test_absolute_path_windows(self):
        h = _hash("evil")
        result = sanitize_attachment_filename("C:\\Windows\\System32\\evil.exe", h)
        assert ":" not in result
        assert result == f"{h[:12]}_evil.exe"

    def test_absolute_path_unix(self):
        h = _hash("evil")
        result = sanitize_attachment_filename("/etc/passwd", h)
        assert not result.startswith("/")
        assert result == f"{h[:12]}_passwd"

    def test_empty_filename(self):
        h = _hash("empty")
        result = sanitize_attachment_filename("", h)
        assert result == f"{h[:12]}_unnamed_attachment"

    def test_dot_only_filename(self):
        h = _hash("dot")
        result = sanitize_attachment_filename("..", h)
        assert result == f"{h[:12]}_unnamed_attachment"

    def test_control_characters(self):
        h = _hash("ctrl")
        result = sanitize_attachment_filename("test\x00\x1f.pdf", h)
        assert "\x00" not in result
        assert "\x1f" not in result

    def test_duplicate_filenames_get_unique_names(self):
        h1 = _hash("content1")
        h2 = _hash("content2")
        name1 = sanitize_attachment_filename("same.pdf", h1)
        name2 = sanitize_attachment_filename("same.pdf", h2)
        assert name1 != name2


class TestValidateStoredPath:
    def test_valid_path(self, tmp_path):
        upload_dir = tmp_path / "uploads"
        upload_dir.mkdir()
        file_path = upload_dir / "1" / "2" / "3" / "file.pdf"
        file_path.parent.mkdir(parents=True)
        assert validate_stored_path(file_path, upload_dir) is True

    def test_path_traversal_rejected(self, tmp_path):
        upload_dir = tmp_path / "uploads"
        upload_dir.mkdir()
        file_path = (upload_dir / ".." / "etc" / "passwd").resolve()
        # resolve() takes it outside — should be rejected
        assert validate_stored_path(file_path, upload_dir) is False

    def test_same_directory(self, tmp_path):
        assert validate_stored_path(tmp_path, tmp_path) is True
