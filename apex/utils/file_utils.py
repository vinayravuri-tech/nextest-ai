"""Filesystem helpers used across APEX agents."""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


def safe_filename(text: str, max_len: int = 60) -> str:
    """Convert arbitrary text to a filesystem-safe slug."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")
    if not cleaned:
        cleaned = "apex"
    return cleaned[:max_len]


def session_id(prefix: str = "APEX") -> str:
    """Build a sortable, human-readable session identifier."""
    return f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"


def write_json(path: Path, data: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return path


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_b64_image(path: Path) -> str:
    """Read an image from disk and return its raw base64 (no data: prefix)."""
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def write_b64_image(path: Path, data_b64: str) -> Path:
    """Write a base64 string back to a file (strips an optional data: prefix)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if data_b64.startswith("data:"):
        # data:image/png;base64,XXXX → keep XXXX
        data_b64 = data_b64.split(",", 1)[-1]
    path.write_bytes(base64.b64decode(data_b64))
    return path


def truncate(text: str, limit: int = 240) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"
