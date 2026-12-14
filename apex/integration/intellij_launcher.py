"""Locate and launch IntelliJ IDEA on Windows.

Search order (first hit wins):

  1. ``APEX_IDEA_EXE`` environment variable — explicit override
  2. ``idea64.exe`` / ``idea.exe`` on PATH (JetBrains Toolbox can put a
     shim there)
  3. JetBrains Toolbox install layout under ``%LOCALAPPDATA%\\JetBrains\\Toolbox\\apps\\IDEA-*\\ch-0\\<ver>\\bin\\idea64.exe``
  4. Program Files for Ultimate + Community editions, latest version wins

Once found, the path is cached for the session so we don't re-scan on
every delivery.

We deliberately avoid invoking IntelliJ's CLI flags (``--line``, etc.) —
they require the IDE's "command-line launcher" feature to be installed,
which not every user has. ``idea64.exe <file>`` works without it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from apex.utils.logger import get_logger


_CACHED_EXE: Optional[Path] = None


def find_intellij() -> Optional[Path]:
    """Return a Path to ``idea64.exe`` or ``None`` if no install found."""
    global _CACHED_EXE
    if _CACHED_EXE is not None and _CACHED_EXE.exists():
        return _CACHED_EXE

    log = get_logger("INTEGRATION-IDE")

    # 1. Env override
    override = os.getenv("APEX_IDEA_EXE")
    if override:
        p = Path(override)
        if p.exists():
            _CACHED_EXE = p
            log.debug("IntelliJ resolved via APEX_IDEA_EXE: %s", p)
            return p
        log.warning("APEX_IDEA_EXE set to %s but file does not exist", override)

    # 2. PATH
    for name in ("idea64.exe", "idea.exe", "idea"):
        which = shutil.which(name)
        if which:
            p = Path(which)
            _CACHED_EXE = p
            log.debug("IntelliJ resolved on PATH: %s", p)
            return p

    # 3. JetBrains Toolbox
    local_appdata = os.getenv("LOCALAPPDATA", "")
    if local_appdata:
        toolbox_root = Path(local_appdata) / "JetBrains" / "Toolbox" / "apps"
        for candidate in _scan_toolbox(toolbox_root):
            _CACHED_EXE = candidate
            log.debug("IntelliJ resolved via Toolbox: %s", candidate)
            return candidate

    # 4. Program Files
    for root in _program_file_roots():
        for candidate in _scan_program_files(root):
            _CACHED_EXE = candidate
            log.debug("IntelliJ resolved via Program Files: %s", candidate)
            return candidate

    log.warning("IntelliJ IDEA not found. Set APEX_IDEA_EXE to override.")
    return None


def open_in_intellij(file_path: Path) -> bool:
    """Open ``file_path`` in IntelliJ. Returns True on launch (not on render).

    On total failure (no IntelliJ found AND default-app open also fails),
    returns False — the caller can surface that to the user. We never raise
    from this function; the IDE-open step is a convenience, not a critical
    path, and a crash here would block code delivery.
    """
    log = get_logger("INTEGRATION-IDE")
    file_path = Path(file_path)
    if not file_path.exists():
        log.warning("open_in_intellij: file does not exist: %s", file_path)
        return False

    exe = find_intellij()
    if exe is not None:
        try:
            # CREATE_NEW_PROCESS_GROUP detaches from our process tree so the
            # IDE survives if APEX exits (e.g. shell quit from the tray).
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
            subprocess.Popen(
                [str(exe), str(file_path)],
                creationflags=flags,
                close_fds=True,
            )
            log.info("Launched IntelliJ on %s", file_path)
            return True
        except OSError as exc:
            log.warning("Failed to launch %s: %s — falling back to default app", exe, exc)

    # Last-ditch: ask Windows to open the .java with the default associated
    # editor. Not as good (might be Notepad) but better than failing silently.
    try:
        if sys.platform == "win32":
            os.startfile(str(file_path))  # type: ignore[attr-defined]
            log.info("Opened %s via default Windows handler", file_path)
            return True
    except OSError as exc:
        log.error("default-app open failed: %s", exc)
    return False


# ────────────────────────────────────────────────────────────────────────
# Scanners
# ────────────────────────────────────────────────────────────────────────
def _scan_toolbox(toolbox_root: Path) -> List[Path]:
    """Toolbox layout: apps/IDEA-U/ch-0/<version>/bin/idea64.exe (and variants)."""
    if not toolbox_root.exists():
        return []
    found: List[Path] = []
    # Walk app dirs whose name starts with IDEA — covers IDEA-U (Ultimate),
    # IDEA-C (Community), IDEA-EAP, etc.
    for app_dir in toolbox_root.glob("IDEA*"):
        for chan in app_dir.glob("ch-*"):
            for version_dir in chan.iterdir():
                if not version_dir.is_dir():
                    continue
                exe = version_dir / "bin" / "idea64.exe"
                if exe.exists():
                    found.append(exe)
    # Prefer newest version by name (Toolbox versions are sortable strings).
    found.sort(key=lambda p: p.parts[-3], reverse=True)
    return found


def _scan_program_files(root: Path) -> List[Path]:
    """Standalone installs: Program Files\\JetBrains\\IntelliJ IDEA <ver>\\bin\\idea64.exe."""
    if not root.exists():
        return []
    jetbrains = root / "JetBrains"
    if not jetbrains.exists():
        return []
    found: List[Path] = []
    for entry in jetbrains.iterdir():
        if not entry.is_dir():
            continue
        if not entry.name.startswith("IntelliJ IDEA"):
            continue
        exe = entry / "bin" / "idea64.exe"
        if exe.exists():
            found.append(exe)
    # Latest version directory wins.
    found.sort(key=lambda p: p.parts[-3], reverse=True)
    return found


def _program_file_roots() -> List[Path]:
    candidates: List[Path] = []
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        raw = os.getenv(env_var)
        if raw:
            candidates.append(Path(raw))
    # Deduplicate while preserving order.
    seen: set[str] = set()
    out: List[Path] = []
    for p in candidates:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out
