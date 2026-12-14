"""CodeDeliverer — write APEX-generated Java into the team repo at the right place.

What it guarantees
------------------
  * **Never overwrites a team-authored file.** APEX writes exclusively into
    a designated subpackage (default ``apex``) under the team's existing
    test source root, so the path APEX targets cannot collide with any
    team-owned file. On conflict (a *previous* APEX delivery sitting at
    the same name), the new file gets a ``_v2``, ``_v3``... suffix.
  * **Package declaration matches the target directory.** ScriptGenerator
    emits a fixed default package; the deliverer rewrites it to the real
    package implied by the chosen path. Java compiles cleanly without
    further edits.
  * **No git mutations.** Delivery only writes files. Branch/commit
    decisions are left to the human reviewer.

Target layout (team repo)
-------------------------
For a test case in module ``rm`` named ``ModuleDashboardForecast``:

    automation/AutomationFramework/
      src/test/java/com/example/app/scripts/
        rm/                            (team-owned)
        apex/                            <— APEX-owned subpackage
          rm/
            ApexModuleDashboardForecastTest.java

Resulting package:

    package com.example.app.scripts.apex.rm;
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.config import get_config
from apex.integration.intellij_launcher import open_in_intellij
from apex.models.generated_script import GeneratedScript
from apex.utils.logger import get_logger


# Layout assumptions for the team's repo. Override at runtime if a team
# ever restructures by passing constructor args.
DEFAULT_JAVA_SRC = "src/test/java"
DEFAULT_BASE_PACKAGE_PARTS = ("com", "example", "app", "scripts")
DEFAULT_APEX_SUBPACKAGE = "apex"


_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")
_PACKAGE_LINE_RE = re.compile(r"^package\s+[^;]+;\s*$", re.MULTILINE)
_CONFLICT_SUFFIX_RE = re.compile(r"_v(\d+)$")
# Detect the actual public class declared in the source. Anchored to ``public class``
# to avoid matching ``new SomeClass()`` constructor calls or annotations.
_PUBLIC_CLASS_RE = re.compile(r"\bpublic\s+(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)\b")


@dataclass
class DeliveryResult:
    """What the deliverer did (or didn't) — serialisable for the run report."""

    delivered: bool                                    # file was written
    target_path: str = ""                              # absolute path of the new file
    target_package: str = ""                           # the rewritten package decl
    feature: str = ""                                  # the module sub-dir under apex/
    original_class_name: str = ""
    final_file_name: str = ""                          # may include _v2 suffix
    renamed_due_to_conflict: bool = False
    ide_opened: bool = False
    ide_error: str = ""                                # populated if IDE launch failed
    error: str = ""                                    # populated if delivery refused
    bytes_written: int = 0
    # Compile gate outcome — empty dict if the gate was skipped (no javac).
    compile_result: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "delivered": self.delivered,
            "target_path": self.target_path,
            "target_package": self.target_package,
            "feature": self.feature,
            "original_class_name": self.original_class_name,
            "final_file_name": self.final_file_name,
            "renamed_due_to_conflict": self.renamed_due_to_conflict,
            "ide_opened": self.ide_opened,
            "ide_error": self.ide_error,
            "error": self.error,
            "bytes_written": self.bytes_written,
            "compile_result": dict(self.compile_result),
            "timestamp": self.timestamp,
        }


class CodeDeliverer:
    """Place a ``GeneratedScript`` into the team repo, optionally opening IntelliJ."""

    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        java_src: str = DEFAULT_JAVA_SRC,
        base_package_parts: tuple = DEFAULT_BASE_PACKAGE_PARTS,
        apex_subpackage: str = DEFAULT_APEX_SUBPACKAGE,
        confidence_floor: Optional[int] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("INTEGRATION-DELIVER")
        self.repo_root = Path(repo_root) if repo_root else (
            Path(self.cfg.local_repo_path) if self.cfg.has_local_repo else None
        )
        self.java_src = java_src
        self.base_package_parts = tuple(base_package_parts)
        self.apex_subpackage = apex_subpackage
        # Refuse to ship generated code below this threshold. Override
        # via APEX_DELIVER_CONFIDENCE_MIN (0-100). Default 50 — a senior
        # engineer wouldn't merge a PR with 25% confidence and 10 review
        # comments either.
        if confidence_floor is None:
            try:
                confidence_floor = int(os.getenv("APEX_DELIVER_CONFIDENCE_MIN", "50"))
            except ValueError:
                confidence_floor = 50
        self.confidence_floor = max(0, min(100, int(confidence_floor)))

    @property
    def available(self) -> bool:
        return self.repo_root is not None and self.repo_root.exists()

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def deliver(
        self,
        script: GeneratedScript,
        *,
        feature: Optional[str] = None,
        open_ide: bool = True,
        dry_run: bool = False,
        skip_compile_check: bool = False,
    ) -> DeliveryResult:
        """Place ``script.java_source`` into the team repo. Returns a result.

        Before writing, the rewritten source is fed to ``javac`` (if
        available); a failed compile aborts delivery so we never pollute
        the team repo with code that won't build. Use
        ``skip_compile_check=True`` to bypass the gate.
        """
        result = DeliveryResult(
            delivered=False,
            original_class_name=script.class_name,
        )

        if not self.available:
            result.error = (
                "deliverer disabled: APEX_LOCAL_REPO_PATH not set or repo missing"
            )
            self.log.warning(result.error)
            return result

        # Confidence gate — refuse to ship low-confidence code into the
        # team repo. The senior crew's whole job is to be honest about
        # quality; pumping bad code into the team's source tree would
        # contradict that. Threshold is configurable via env.
        if (script.confidence < self.confidence_floor
                and not getattr(script, "_force_low_confidence", False)):
            reason = (
                f"refusing delivery: confidence {script.confidence}% is below the "
                f"APEX_DELIVER_CONFIDENCE_MIN={self.confidence_floor}% threshold. "
                f"{len(script.review_comments)} review comment(s) need human attention."
            )
            result.error = reason
            self.log.warning(reason)
            # Speak it — makes APEX feel principled, not over-eager.
            try:
                from apex.voice.tts import speak
                speak(
                    f"This generated test came in at {script.confidence} percent confidence "
                    f"with {len(script.review_comments)} review comments. "
                    "I won't ship it to the team repo. Open the panel comments and rewrite "
                    "before merging.",
                    blocking=False,
                )
            except Exception:
                pass
            try:
                from apex.observability import publish
                publish(
                    agent="deliverer",
                    action="refused (low confidence)",
                    why=reason,
                    confidence=script.confidence,
                    severity="warn",
                    evidence={
                        "review_comments": len(script.review_comments),
                        "threshold": self.confidence_floor,
                    },
                )
            except Exception:
                pass
            return result

        # Where to put it
        feature_dir = self._derive_feature(feature=feature, script=script)
        target_dir = self._target_dir(feature_dir)
        target_package = self._package_for(target_dir)
        result.feature = feature_dir
        result.target_package = target_package

        # Filename + conflict suffix
        final_name = self._resolve_conflict_name(target_dir, script.class_name)
        result.final_file_name = final_name
        result.renamed_due_to_conflict = not final_name.startswith(script.class_name + ".")

        target_path = target_dir / final_name
        result.target_path = str(target_path)

        rewritten = self._rewrite_for_target(
            java_source=script.java_source,
            new_package=target_package,
            new_class_name=Path(final_name).stem,
            old_class_name=script.class_name,
        )

        # Compile gate — refuse delivery if javac says the rewritten source
        # doesn't parse. Skipped automatically when javac is unavailable.
        if not skip_compile_check:
            from apex.quality.compile_check import check_source
            compile_outcome = check_source(rewritten, class_name=Path(final_name).stem)
            result.compile_result = compile_outcome.to_dict()
            if not compile_outcome.ok and not compile_outcome.skipped:
                err_lines = ", ".join(
                    f"L{e.line}: {e.message}" for e in compile_outcome.errors[:3]
                )
                result.error = f"compile gate failed ({compile_outcome.reason}): {err_lines}"
                self.log.warning("Refusing delivery; compile gate failed: %s", err_lines)
                return result

        if dry_run:
            self.log.info("[dry-run] would write %d bytes to %s", len(rewritten), target_path)
            result.bytes_written = len(rewritten)
            return result

        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            target_path.write_text(rewritten, encoding="utf-8")
        except OSError as exc:
            result.error = f"write failed: {exc}"
            self.log.error(result.error)
            return result

        result.delivered = True
        result.bytes_written = len(rewritten)
        self.log.info(
            "Delivered %s (%d bytes) -> %s [package %s]%s",
            script.class_name, len(rewritten), target_path, target_package,
            "  (renamed to avoid conflict)" if result.renamed_due_to_conflict else "",
        )

        if open_ide:
            try:
                opened = open_in_intellij(target_path)
                result.ide_opened = opened
                if not opened:
                    result.ide_error = "IntelliJ not found and default-app open failed"
            except Exception as exc:  # noqa: BLE001 — IDE launch is best-effort
                result.ide_error = f"{exc.__class__.__name__}: {exc}"

        return result

    def deliver_file(
        self,
        java_file: Path,
        *,
        class_name: Optional[str] = None,
        feature: Optional[str] = None,
        open_ide: bool = True,
        dry_run: bool = False,
    ) -> DeliveryResult:
        """Convenience: deliver a Java file that's already on disk (e.g. from output/generated/)."""
        java_file = Path(java_file)
        if not java_file.exists():
            r = DeliveryResult(delivered=False, error=f"file not found: {java_file}")
            return r
        src = java_file.read_text(encoding="utf-8")
        cls = class_name or java_file.stem
        script = GeneratedScript(
            class_name=cls,
            file_name=java_file.name,
            java_source=src,
            conventions_used="",
            confidence=100,
        )
        return self.deliver(script, feature=feature, open_ide=open_ide, dry_run=dry_run)

    # ─────────────────────────────────────────────────────────────────────
    # Placement decisions
    # ─────────────────────────────────────────────────────────────────────
    def _derive_feature(self, *, feature: Optional[str], script: GeneratedScript) -> str:
        """Pick the feature subdirectory under apex/.

        Priority:
          1. explicit ``feature`` arg
          2. heuristic from ``script.class_name`` (strip ``Apex`` prefix
             + ``Test`` suffix, lowercase first token)
          3. ``unsorted`` as a safety net
        """
        if feature:
            return _sanitize_feature(feature)
        # Strip "Apex" prefix + "Test" suffix, take the first token.
        name = script.class_name
        if name.startswith("Apex"):
            name = name[4:]
        if name.endswith("Test"):
            name = name[:-4]
        # First chunk of consecutive uppercase letters or first capitalised word.
        m = re.match(r"^([A-Z]+(?=[A-Z][a-z])|[A-Z][a-z0-9]+)", name)
        if m:
            return _sanitize_feature(m.group(1))
        return "unsorted"

    def _target_dir(self, feature_dir: str) -> Path:
        """Return absolute path to the deliverer's target directory."""
        assert self.repo_root is not None
        path = self.repo_root / self.java_src
        for part in self.base_package_parts:
            path = path / part
        path = path / self.apex_subpackage / feature_dir
        return path

    def _package_for(self, target_dir: Path) -> str:
        """Convert a path under java_src to a dotted Java package."""
        # Find the index of ``java`` in the resolved path; everything after
        # that and the file (if present) is the package.
        parts = target_dir.parts
        try:
            idx = max(i for i, p in enumerate(parts) if p.lower() == "java")
        except ValueError:
            # Fallback: build from constants directly.
            return ".".join(self.base_package_parts + (self.apex_subpackage,))
        pkg_parts = parts[idx + 1:]
        return ".".join(pkg_parts) or ".".join(self.base_package_parts + (self.apex_subpackage,))

    def _resolve_conflict_name(self, target_dir: Path, class_name: str) -> str:
        """If ``<ClassName>.java`` exists, append ``_v2``/``_v3``/... and update class name."""
        base = class_name
        candidate = target_dir / f"{base}.java"
        if not candidate.exists():
            return candidate.name
        # Pick the next free suffix.
        n = 2
        while True:
            candidate = target_dir / f"{base}_v{n}.java"
            if not candidate.exists():
                return candidate.name
            n += 1
            if n > 999:
                # Last-ditch: epoch timestamp suffix. Effectively unique.
                ts = int(datetime.now(timezone.utc).timestamp())
                return f"{base}_v{ts}.java"

    # ─────────────────────────────────────────────────────────────────────
    # Source rewriting
    # ─────────────────────────────────────────────────────────────────────
    def _rewrite_for_target(
        self,
        *,
        java_source: str,
        new_package: str,
        new_class_name: str,
        old_class_name: str,
    ) -> str:
        """Rewrite package declaration and, if the filename changed, the public class name.

        Java requires the filename to match the public class name, so when
        we apply a conflict suffix (``_v2``) we must rename BOTH. The
        ``old_class_name`` passed in is derived from the original filename
        and may not match what the source actually declares (Sonnet
        sometimes emits a different class name). We detect the declared
        public class from the source itself and rename that.
        """
        out = java_source
        new_pkg_line = f"package {new_package};"
        if _PACKAGE_LINE_RE.search(out):
            out = _PACKAGE_LINE_RE.sub(new_pkg_line, out, count=1)
        else:
            out = self._inject_package_line(out, new_pkg_line)

        if new_class_name != old_class_name:
            # Find the actual public class in the source — this is what Java
            # cares about for filename matching, not the filename we started
            # with on disk.
            declared = _PUBLIC_CLASS_RE.search(out)
            source_class = declared.group(1) if declared else old_class_name
            # Word-bounded so we don't touch ``ApexFooTest2`` when renaming
            # ``ApexFooTest``.
            class_re = re.compile(rf"\b{re.escape(source_class)}\b")
            out = class_re.sub(new_class_name, out)
        return out

    @staticmethod
    def _inject_package_line(source: str, package_line: str) -> str:
        """Insert ``package_line`` after any leading block comment, before the first non-comment line."""
        lines = source.splitlines(keepends=True)
        insert_at = 0
        in_block = False
        for i, line in enumerate(lines):
            stripped = line.strip()
            if in_block:
                if "*/" in stripped:
                    in_block = False
                insert_at = i + 1
                continue
            if stripped.startswith("/*"):
                in_block = "*/" not in stripped
                insert_at = i + 1
                continue
            if stripped.startswith("//") or stripped == "":
                insert_at = i + 1
                continue
            # First non-comment line — insert before it.
            insert_at = i
            break
        lines.insert(insert_at, package_line + "\n\n")
        return "".join(lines)


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _sanitize_feature(text: str) -> str:
    """Lowercase, strip non-alphanumeric, default to 'unsorted'."""
    s = (text or "").strip().lower()
    s = _NON_ALNUM_RE.sub("", s)
    return s or "unsorted"


def find_latest_generated(generated_dir: Path) -> Optional[Path]:
    """Return the most-recently-modified ``.java`` file in ``generated_dir``, or None."""
    if not generated_dir.exists():
        return None
    candidates = [p for p in generated_dir.glob("*.java") if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)
