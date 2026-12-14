"""LocalRepoSource — filesystem-backed equivalent of ``ado.repos_client.ReposClient``.

Read-only. Implements the same two methods the rest of APEX consumes:

  - ``list_files(path_prefix, branch=None, extension=None)``
  - ``get_file_content(path, branch=None)``

Returned shape matches the Azure client's exactly, so ``ConventionLearner``
and ``RepoIndex`` can swap backends with no other changes.

Path conventions
----------------
The ``path`` field returned by ``list_files`` and accepted by
``get_file_content`` is **relative to the repo root**, normalised to
forward slashes, and starts with ``/``. This matches the shape Azure
returns and means downstream module-extraction regexes work unmodified
on either backend.

The ``objectId`` field has no Git SHA available — we synthesise a stable
"file fingerprint" from ``mtime + size``. That's enough for the
``RepoIndex`` SHA-cache to detect changes and re-embed only the files
that have actually been edited since the last index.

The ``branch`` parameter is accepted for API compatibility but ignored —
local sources read whatever is currently checked out on disk.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.utils.logger import get_logger


# Directories we never traverse. .git is the obvious one; the others are
# build/cache artifacts that just bloat indexing without adding signal.
SKIP_DIRS = {
    ".git", ".svn", ".hg",
    "node_modules", ".venv", "venv", ".env",
    "target", "build", "out", "bin",
    ".gradle", ".idea", ".vscode",
    "__pycache__", ".pytest_cache",
    "logs", "log",
}

# Hard cap on how many files we'll enumerate. A typical automation
# repo has a few hundred Java files; 50_000 gives plenty of headroom while
# preventing a runaway scan if APEX_LOCAL_REPO_PATH is pointed at the wrong
# directory (e.g. someone's home folder).
MAX_FILES = 50_000


class LocalRepoSource:
    """Read-only filesystem source matching the ReposClient API surface."""

    def __init__(self, root_path: Path) -> None:
        self.root = Path(root_path).expanduser().resolve()
        self.log = get_logger("CODER-LOCAL")
        if not self.root.exists():
            raise RuntimeError(f"Local repo path does not exist: {self.root}")
        if not self.root.is_dir():
            raise RuntimeError(f"Local repo path is not a directory: {self.root}")
        self.log.debug("LocalRepoSource rooted at %s", self.root)

    # ─────────────────────────────────────────────────────────────────────
    # API parity with ReposClient (read methods)
    # ─────────────────────────────────────────────────────────────────────
    def list_files(
        self,
        *,
        path_prefix: str = "/",
        branch: Optional[str] = None,
        extension: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return file metadata under ``path_prefix`` recursively.

        Each item: ``{"path": "/...", "objectId": "<mtime-size>", "size": int, "isFolder": bool}``.
        """
        del branch  # local sources don't honour branches; kept for API parity

        rel_prefix = path_prefix.lstrip("/").lstrip("\\")
        scan_root = self.root / rel_prefix if rel_prefix else self.root
        if not scan_root.exists() or not scan_root.is_dir():
            self.log.debug("path_prefix %r does not exist under %s", path_prefix, self.root)
            return []

        ext = extension.lower() if extension else None
        results: List[Dict[str, Any]] = []
        count = 0

        # We use os.walk-style traversal via Path.iterdir + a stack so we can
        # prune SKIP_DIRS without descending into them at all.
        stack: List[Path] = [scan_root]
        while stack:
            current = stack.pop()
            try:
                entries = list(current.iterdir())
            except (PermissionError, OSError) as exc:
                self.log.debug("Skipping %s: %s", current, exc)
                continue

            for entry in entries:
                if count >= MAX_FILES:
                    self.log.warning(
                        "Hit MAX_FILES=%d while scanning %s — results truncated",
                        MAX_FILES, scan_root,
                    )
                    return results

                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue

                if is_dir:
                    if entry.name in SKIP_DIRS or entry.name.startswith("."):
                        continue
                    stack.append(entry)
                    continue

                if ext and not entry.name.lower().endswith(ext):
                    continue

                try:
                    stat = entry.stat()
                except OSError:
                    continue

                rel = entry.relative_to(self.root).as_posix()
                results.append({
                    "path": "/" + rel,
                    "objectId": f"{int(stat.st_mtime)}-{stat.st_size}",
                    "commitId": "",
                    "size": int(stat.st_size),
                    "isFolder": False,
                })
                count += 1

        return results

    def get_file_content(self, *, path: str, branch: Optional[str] = None) -> str:
        """Read a file's content as decoded UTF-8 text. Returns '' on failure."""
        del branch  # local sources don't honour branches

        rel = path.lstrip("/").lstrip("\\").replace("\\", "/")
        full = (self.root / rel).resolve()

        # Defensive: refuse to read anything outside the repo root, even if
        # the caller passed a malicious '../' path.
        try:
            full.relative_to(self.root)
        except ValueError:
            self.log.warning("Refusing to read path outside repo root: %s", path)
            return ""

        try:
            return full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # Some Java files may be Latin-1 in older codebases.
            try:
                return full.read_text(encoding="latin-1")
            except OSError:
                return ""
        except OSError as exc:
            self.log.debug("Could not read %s: %s", full, exc)
            return ""

    # ─────────────────────────────────────────────────────────────────────
    # Compatibility stubs for ReposClient methods that don't apply locally
    # ─────────────────────────────────────────────────────────────────────
    def get_repo_id(self) -> str:
        """Return the absolute root path as a stand-in repo id."""
        return str(self.root)

    def get_branch_tip(self, branch: str) -> str:  # noqa: D401, ARG002
        """Local sources have no branch concept — return empty string."""
        return ""
