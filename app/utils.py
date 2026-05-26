from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path


def sanitize_attachment_filename(filename: str, content_hash: str) -> str:
    """Sanitize a filename for safe local storage.

    - Strips path separators, absolute paths, .. traversal, control chars
    - Falls back to a hash-based name if sanitization leaves nothing useful
    - Prepends first 12 chars of SHA-256 to avoid collisions
    """
    # Remove path components and normalize
    name = os.path.basename(filename)
    name = name.lstrip("/").lstrip("\\")

    # Remove control characters (ASCII 0-31, 127)
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)

    # Replace path separators with underscore (for any that remain)
    name = name.replace("/", "_").replace("\\", "_")

    # Strip leading dots to prevent hidden files
    name = name.lstrip(".")

    if not name:
        name = "unnamed_attachment"

    prefix = content_hash[:12] if len(content_hash) >= 12 else content_hash
    return f"{prefix}_{name}"


def validate_stored_path(stored_path: Path, upload_dir: Path) -> bool:
    """Verify that a resolved file path is within the upload directory."""
    try:
        resolved = stored_path.resolve()
        base = upload_dir.resolve()
        return str(resolved).startswith(str(base) + os.sep) or resolved == base
    except (ValueError, OSError):
        return False
