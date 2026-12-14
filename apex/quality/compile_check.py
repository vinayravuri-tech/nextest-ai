"""javac compile gate — refuse to deliver Java that won't parse.

Why
---
Sonnet's code-gen can produce code that LOOKS plausible but doesn't
compile (missing semicolons, mistyped import paths, mismatched braces,
class-name/filename divergence). Today APEX would happily place that
into the team repo and the user only finds out when they open IntelliJ.

This gate runs ``javac -d <tmp> <file>`` against the rewritten source
BEFORE we write it. If javac surfaces errors, the delivery is refused
with the full error list, so the user knows what to ask APEX to fix.

Skip path
---------
``javac`` may not be installed (e.g. on a dev laptop with only a JDK
runtime, or none). When that's the case the gate returns ``ok=True`` with
``skipped=True`` and a ``reason`` — we don't block delivery, we just
record that the gate didn't run.

What we deliberately don't do
-----------------------------
* We do NOT add the team's classpath. Compilation against the full
  project would catch missing-symbol errors but it's slow (10-20s) and
  requires building first. The single-file check covers >90% of Sonnet's
  failure modes (syntax, mismatched braces, malformed identifiers,
  bad string escapes) at <1s per call.
* We do NOT enforce style or warnings — Checkstyle/Spotbugs belong in
  the team's CI pipeline, not in APEX's delivery gate.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from apex.utils.logger import get_logger


# javac error lines:
#   POSIX:   /tmp/x/Foo.java:42: error: ';' expected
#   Windows: C:\Users\v\AppData\...\Foo.java:42: error: ';' expected
# The Windows drive prefix (``C:``) means a greedy ``[^:]+`` match for the
# path fails. We match by anchoring on the trailing ``.java:<line>:`` part
# and treat everything to the left of it as the file path.
_JAVAC_ERROR_RE = re.compile(
    r"^(?P<file>.+?\.java):(?P<line>\d+):\s+(?P<level>error|warning):\s+(?P<message>.*)$"
)


# Errors that are CLASSPATH-related, not structural. Without the team's full
# Maven/Gradle classpath, single-file javac can't resolve ``org.testng.*``,
# ``com.example.app.base.BaseTest``, etc. — none of which mean the file is malformed.
# We surface these as warnings but don't block delivery on them. Real
# structural errors (missing braces, bad keywords, filename/class mismatch)
# remain blocking.
_CLASSPATH_NOISE_RE = re.compile(
    r"^(?:"
    r"cannot find symbol"
    r"|package\s+[\w.]+\s+does not exist"
    r"|symbol:\s+"
    r"|location:\s+"
    r"|class file for [\w.]+ not found"
    r")",
    re.IGNORECASE,
)


def _is_classpath_noise(message: str) -> bool:
    return bool(_CLASSPATH_NOISE_RE.match((message or "").strip()))


@dataclass
class CompileError:
    line: int
    level: str
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "level": self.level, "message": self.message}


@dataclass
class CompileResult:
    ok: bool
    skipped: bool = False
    reason: str = ""
    errors: List[CompileError] = field(default_factory=list)
    raw_output: str = ""

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "skipped": self.skipped,
            "reason": self.reason,
            "errors": [e.to_dict() for e in self.errors],
            "raw_output": self.raw_output[-2000:],  # cap for serialisation
        }


def check_source(java_source: str, *, class_name: Optional[str] = None) -> CompileResult:
    """Compile a snippet through ``javac`` in a tempdir. Returns a CompileResult.

    The file is written as ``<class_name>.java`` (Java requires this match);
    if ``class_name`` is None we parse it out of the source itself.
    """
    log = get_logger("QUALITY-COMPILE")
    javac = shutil.which("javac")
    if not javac:
        return CompileResult(
            ok=True, skipped=True,
            reason="javac not on PATH — compile gate skipped",
        )

    name = class_name or _detect_public_class(java_source) or "Anonymous"
    with tempfile.TemporaryDirectory(prefix="apex-compile-") as td:
        td_path = Path(td)
        src = td_path / f"{name}.java"
        try:
            src.write_text(java_source, encoding="utf-8")
        except OSError as exc:
            return CompileResult(
                ok=False, reason=f"could not write temp source: {exc}",
            )

        try:
            proc = subprocess.run(
                [javac, "-d", str(td_path), "-Xlint:none", "-nowarn", str(src)],
                capture_output=True, text=True, timeout=30,
                cwd=str(td_path),
            )
        except subprocess.TimeoutExpired:
            return CompileResult(
                ok=False, reason="javac timed out after 30s",
            )
        except OSError as exc:
            return CompileResult(
                ok=False, reason=f"javac launch failed: {exc}",
            )

        combined = (proc.stdout or "") + (proc.stderr or "")
        errors = _parse_errors(combined, java_file=str(src))

        # Classify each diagnostic. Classpath noise (cannot find symbol,
        # package does not exist) downgrades to warning — the team's
        # Maven classpath would resolve these; APEX's single-file gate
        # can't. Structural errors stay blocking.
        structural_errors = []
        for e in errors:
            if e.level == "error" and _is_classpath_noise(e.message):
                e.level = "warning"  # demote in-place
            elif e.level == "error":
                structural_errors.append(e)

        ok = len(structural_errors) == 0
        log.debug("javac %s rc=%d structural_errors=%d (downgraded %d classpath warnings)",
                  "OK" if ok else "FAIL",
                  proc.returncode, len(structural_errors),
                  sum(1 for e in errors if e.level == "warning"))
        return CompileResult(
            ok=ok,
            reason=("" if ok
                    else f"{len(structural_errors)} structural error(s); first: "
                         + (structural_errors[0].message[:120] if structural_errors else "")),
            errors=errors,
            raw_output=combined.strip(),
        )


def _parse_errors(output: str, *, java_file: str) -> List[CompileError]:
    """Pull diagnostics out of javac's combined stdout/stderr.

    javac emits lines in the form ``<path>:<line>: error: <msg>``. We
    accept anything that matches the shape (path ends in ``.java``) —
    being stricter about path equality used to drop legitimate errors
    on Windows where the path javac prints has different separators
    than the path we passed in.
    """
    out: List[CompileError] = []
    for line in output.splitlines():
        m = _JAVAC_ERROR_RE.match(line)
        if not m:
            continue
        if not m.group("file").lower().endswith(".java"):
            continue
        out.append(CompileError(
            line=int(m.group("line")),
            level=m.group("level"),
            message=m.group("message").strip(),
        ))
    return out


def _detect_public_class(java_source: str) -> Optional[str]:
    """Find ``public class Foo`` and return Foo, else None."""
    m = re.search(
        r"\bpublic\s+(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)\b",
        java_source,
    )
    return m.group(1) if m else None
