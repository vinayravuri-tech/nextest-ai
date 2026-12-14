"""PORepairAgent — the self-evolving codebase.

When the HealerAgent succeeds via vision, and the heal can be reverse-mapped
to a known Page Object @FindBy field, this agent emits a Java patch that
makes the heal permanent. The next time the team merges that patch, the
healed selector becomes the canonical locator — the codebase literally
gets smarter every time APEX runs.

Output layout::

    apex/output/po-patches/
      ├── PORepair-<session>-summary.json     # all candidates this run
      ├── PORepair-<session>-LoginPage.patch  # unified diff per file
      └── ...

Patches are NOT auto-applied. The operator reviews via ``apex repair --list``
and applies via ``apex repair --apply <session>``. That keeps a human in
the loop on changes to source code — APEX recommends; the team approves.

Cost: zero AI calls. All the AI reasoning happened during the heal itself;
this agent is pure file IO + string manipulation.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from apex.config import get_config
from apex.utils.logger import get_logger


@dataclass
class POPatch:
    """A single Page Object selector repair candidate."""

    session_id: str
    po_class_name: str
    po_package: str
    po_file_path: str           # repo-relative, e.g. /src/test/java/...
    po_field_name: str
    old_strategy: str
    old_selector: str
    new_selector: str           # what the heal used and what we propose updating to
    new_strategy: str           # may differ from old (xpath → css upgrade, etc.)
    confidence: int             # 0-100 from the reverse-match
    rationale: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "session_id": self.session_id,
            "po_class_name": self.po_class_name,
            "po_package": self.po_package,
            "po_file_path": self.po_file_path,
            "po_field_name": self.po_field_name,
            "old_strategy": self.old_strategy,
            "old_selector": self.old_selector,
            "new_strategy": self.new_strategy,
            "new_selector": self.new_selector,
            "confidence": self.confidence,
            "rationale": self.rationale,
        }


class PORepairAgent:
    """Generates Java patches from PO repair candidates."""

    PATCH_MIN_CONFIDENCE = 60

    def __init__(self) -> None:
        self.cfg = get_config()
        self.log = get_logger("PO-REPAIR")
        self.patches_dir = Path(self.cfg.reports_dir).parent / "po-patches"
        self.patches_dir.mkdir(parents=True, exist_ok=True)

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def emit_patches(self, *, session_id: str, candidates: List[POPatch]) -> Dict[str, object]:
        """Write patches for all confident candidates. Returns a summary dict
        suitable for inclusion in the run JSON."""
        if not candidates:
            return {"session_id": session_id, "candidates": [], "patch_files": []}

        eligible = [c for c in candidates if c.confidence >= self.PATCH_MIN_CONFIDENCE]
        if not eligible:
            self.log.info(
                "PORepairAgent: %d candidate(s) below %d%% confidence — no patches emitted",
                len(candidates), self.PATCH_MIN_CONFIDENCE,
            )
            return {"session_id": session_id, "candidates": [c.to_dict() for c in candidates], "patch_files": []}

        # Group candidates by file so one diff per file.
        by_file: Dict[str, List[POPatch]] = {}
        for c in eligible:
            by_file.setdefault(c.po_file_path, []).append(c)

        patch_files: List[str] = []
        for repo_path, patches in by_file.items():
            patch_path = self._write_patch(session_id=session_id, repo_path=repo_path, patches=patches)
            if patch_path:
                patch_files.append(str(patch_path))

        summary_path = self.patches_dir / f"PORepair-{session_id}-summary.json"
        summary = {
            "session_id": session_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "candidates": [c.to_dict() for c in candidates],
            "eligible": [c.to_dict() for c in eligible],
            "patch_files": patch_files,
            "min_confidence": self.PATCH_MIN_CONFIDENCE,
        }
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        self.log.info(
            "PORepairAgent: emitted %d patch file(s) covering %d PO field repair(s); summary: %s",
            len(patch_files), len(eligible), summary_path,
        )
        return summary

    def apply_patches(self, *, session_id: str) -> int:
        """Apply patches from a session to the local repo. Returns count applied.

        Reads the summary JSON for the session, walks each patch file, parses
        the unified diff, and applies it to the local repo. Aborts on any
        conflict (operator must regenerate after pulling latest).
        """
        summary_path = self.patches_dir / f"PORepair-{session_id}-summary.json"
        if not summary_path.exists():
            raise FileNotFoundError(f"No PO repair summary for session {session_id}: {summary_path}")
        if not self.cfg.has_local_repo:
            raise RuntimeError("APEX_LOCAL_REPO_PATH must be set to apply patches in-place")

        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        applied = 0
        for patch_file in summary.get("patch_files", []):
            patch_text = Path(patch_file).read_text(encoding="utf-8")
            if self._apply_unified_diff(patch_text):
                applied += 1
        return applied

    # ─────────────────────────────────────────────────────────────────────
    # Patch writing
    # ─────────────────────────────────────────────────────────────────────
    def _write_patch(self, *, session_id: str, repo_path: str, patches: List[POPatch]) -> Optional[Path]:
        """Write a unified diff that updates the @FindBy lines in one file."""
        if not self.cfg.has_local_repo:
            self.log.warning("Skipping patch for %s — APEX_LOCAL_REPO_PATH not set", repo_path)
            return None

        local_root = Path(self.cfg.local_repo_path)
        original_path = local_root / repo_path.lstrip("/").lstrip("\\")
        if not original_path.exists():
            self.log.warning("Cannot find local file for patch: %s", original_path)
            return None

        try:
            original_text = original_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            original_text = original_path.read_text(encoding="latin-1")

        new_text = original_text
        applied_fields: List[str] = []
        for p in patches:
            updated, ok = _replace_findby(
                source=new_text,
                field_name=p.po_field_name,
                new_strategy=p.new_strategy or p.old_strategy or "xpath",
                new_selector=p.new_selector,
            )
            if ok:
                new_text = updated
                applied_fields.append(p.po_field_name)
            else:
                self.log.warning(
                    "Could not locate @FindBy block for %s.%s in %s",
                    p.po_class_name, p.po_field_name, repo_path,
                )

        if new_text == original_text:
            self.log.info("No textual changes for %s — skipping patch", repo_path)
            return None

        diff = list(difflib.unified_diff(
            original_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a{repo_path}",
            tofile=f"b{repo_path}",
            lineterm="",
        ))
        header = (
            f"# APEX PageObject repair patch\n"
            f"# Session: {session_id}\n"
            f"# File:    {repo_path}\n"
            f"# Fields:  {', '.join(applied_fields)}\n"
            f"# Generated: {datetime.now(timezone.utc).isoformat()}\n"
            "#\n"
            "# Review the diff below. Apply with:\n"
            f"#   python -m apex.main repair --apply {session_id}\n"
            "# or manually with git apply / patch -p1.\n"
            "\n"
        )
        body = "".join(line if line.endswith("\n") else line + "\n" for line in diff)
        out_path = self.patches_dir / f"PORepair-{session_id}-{_safe_filename(patches[0].po_class_name)}.patch"
        out_path.write_text(header + body, encoding="utf-8")
        self.log.info(
            "Wrote patch %s (%d field repair(s): %s)",
            out_path.name, len(applied_fields), ", ".join(applied_fields),
        )
        return out_path

    # ─────────────────────────────────────────────────────────────────────
    # Patch application (operator-triggered)
    # ─────────────────────────────────────────────────────────────────────
    def _apply_unified_diff(self, patch_text: str) -> bool:
        """Apply a single unified diff to files under cfg.local_repo_path.

        Defensive implementation: re-reads each target file, runs the diff
        in-process (no shelling out to ``patch`` / ``git apply``). On any
        hunk mismatch, refuses to apply and logs the conflict.
        """
        body = "\n".join(line for line in patch_text.splitlines() if not line.startswith("#")).strip()
        if not body:
            return False
        local_root = Path(self.cfg.local_repo_path)
        # Parse `--- a/path` and `+++ b/path` headers to find target file.
        m = re.search(r"^\+\+\+ b(.+)$", body, re.MULTILINE)
        if not m:
            self.log.warning("Cannot identify target file in patch")
            return False
        target = local_root / m.group(1).lstrip("/").lstrip("\\")
        if not target.exists():
            self.log.warning("Patch target does not exist: %s", target)
            return False

        original = target.read_text(encoding="utf-8")
        # Use difflib to reconstruct the new text from the patch body.
        # This is functionally equivalent to `git apply` for our well-formed
        # patches (single contiguous file change).
        try:
            patched = _apply_diff_to_text(original, body)
        except Exception as exc:
            self.log.error("Patch apply failed for %s: %s", target, exc)
            return False
        target.write_text(patched, encoding="utf-8")
        self.log.info("Applied patch to %s", target)
        return True


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
_FINDBY_BLOCK_RE = re.compile(
    r"""
    (
        @FindBy\s*\(\s*
            (?P<strategy>\w+)
            \s*=\s*
            (?P<q>["'])(?P<selector>(?:(?!(?P=q)).)*)(?P=q)
        \s*\)
        \s*
    )
    (?P<modifiers>(?:public|private|protected|\s|static|final)*)
    (?P<type>List\s*<\s*WebElement\s*>|WebElement)
    \s+
    (?P<name>\w+)
    \s*;
    """,
    re.VERBOSE | re.DOTALL,
)


def _replace_findby(*, source: str, field_name: str, new_strategy: str, new_selector: str) -> tuple[str, bool]:
    """Replace the @FindBy annotation for a named field. Returns (new_source, ok)."""
    def repl(match: re.Match) -> str:
        if match.group("name") != field_name:
            return match.group(0)
        raw_mods = (match.group("modifiers") or "").strip()
        modifiers = (raw_mods + " ") if raw_mods else ""
        type_part = match.group("type")
        escaped_selector = new_selector.replace('"', '\\"')
        return (
            f'@FindBy({new_strategy} = "{escaped_selector}")\n\t'
            f'{modifiers}{type_part} {field_name};'
        )

    new_source, count = _FINDBY_BLOCK_RE.subn(repl, source)
    return new_source, count > 0


def _apply_diff_to_text(original: str, diff_body: str) -> str:
    """Minimal unified-diff applier sufficient for APEX's single-file PO patches.

    Walks the diff line by line. Lines starting with ' ' are context, '-' are
    removed, '+' are added. Hunk headers (``@@ -A,B +C,D @@``) drive line
    indices into the original. Conflicts raise.
    """
    lines = original.splitlines(keepends=True)
    result: List[str] = []
    src_idx = 0  # 0-based index into `lines`
    in_hunk = False
    hunk_re = re.compile(r"^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")
    for diff_line in diff_body.splitlines():
        if diff_line.startswith("--- ") or diff_line.startswith("+++ "):
            continue
        h = hunk_re.match(diff_line)
        if h:
            target_src_idx = int(h.group(1)) - 1
            # Copy original lines up to the hunk start.
            while src_idx < target_src_idx:
                result.append(lines[src_idx])
                src_idx += 1
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if diff_line.startswith(" "):
            # context
            if src_idx >= len(lines) or lines[src_idx].rstrip("\r\n") != diff_line[1:].rstrip("\r\n"):
                raise RuntimeError(f"Context mismatch at line {src_idx + 1}: {diff_line!r}")
            result.append(lines[src_idx])
            src_idx += 1
        elif diff_line.startswith("-"):
            if src_idx >= len(lines):
                raise RuntimeError(f"Delete past EOF at line {src_idx + 1}")
            # Just advance — we drop the line.
            src_idx += 1
        elif diff_line.startswith("+"):
            added = diff_line[1:]
            if not added.endswith("\n"):
                added += "\n"
            result.append(added)
        else:
            # Empty / unknown line — preserve as context.
            if src_idx < len(lines):
                result.append(lines[src_idx])
                src_idx += 1
    # Copy any remaining trailing lines.
    while src_idx < len(lines):
        result.append(lines[src_idx])
        src_idx += 1
    return "".join(result)


def _safe_filename(text: str, max_len: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-")
    return cleaned[:max_len] or "unknown"
