"""ConventionLearner — extract Java team style from sample files.

Reads 1-N Java sample files, hands them to Sonnet, and gets back a plain-text
conventions document the script generator will follow.

Sample resolution order:
  1. Explicit ``samples`` argument (caller-provided file paths or in-memory dicts).
  2. Local repo path via ``APEX_LOCAL_REPO_PATH`` (when set + exists). Reads
     directly from the filesystem — no Azure required.
  3. Live Azure Repos sampling via ``ReposClient`` (when ``has_azure`` and
     ``AZURE_REPO_NAME`` are set). Pulls a curated spread of Java test files
     across modules so the conventions document captures the breadth of the
     real repo, not just one corner.
  4. Bundled ``apex/codegen/samples/*.java`` (always present).

The conventions string is cached on the instance so it isn't regenerated
for every run inside one process. The cache key is the *signature* of the
sample inputs (paths + Azure objectIds), so different repo states produce
different conventions docs.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.prompt_library import PromptLibrary
from apex.config import get_config
from apex.utils.logger import get_logger

_BUNDLED_SAMPLES_DIR = Path(__file__).resolve().parent / "samples"

# Default repo sampling parameters. Sized for real enterprise integration-test
# repos — files often run 20-50KB. We skip the truly huge outliers entirely
# (saves I/O), then per-file content is further truncated by the prompt
# builder so 12 samples don't blow the prompt budget.
DEFAULT_REPO_PATH_PREFIX = "/src/test/java"
DEFAULT_SAMPLE_BUDGET = 12
DEFAULT_PER_MODULE_CAP = 2          # avoid sampling 12 files all from one module
DEFAULT_MAX_FILE_SIZE = 60_000      # bytes — skip the truly giant test classes


class ConventionLearner:
    """Reads Java samples and produces a conventions document via Sonnet."""

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        repos_client: Optional["object"] = None,  # apex.ado.ReposClient at runtime
    ):
        self.cfg = get_config()
        self.sonnet = sonnet or ClaudeSonnetClient()
        self._repos = repos_client  # lazy
        self.log = get_logger("CODER-CONV")
        self._cached: Optional[str] = None
        self._cached_signature: Optional[str] = None

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def learn(self, samples: Optional[Iterable[Union[Path, Dict[str, str]]]] = None) -> str:
        """Return a conventions document string for downstream code generation.

        ``samples`` may contain:
          - ``Path`` instances pointing at files on disk
          - ``{"path": "...", "content": "..."}`` dicts (already loaded)
        """
        loaded, signature = self._resolve_samples(samples)
        if not loaded:
            self.log.warning("No Java samples available — generator will use idiomatic defaults")
            return ""

        if self._cached and self._cached_signature == signature:
            return self._cached

        self.log.info(
            "Learning conventions from %d sample file(s): %s",
            len(loaded),
            ", ".join(Path(s["path"]).name for s in loaded[:6]) + (" + more" if len(loaded) > 6 else ""),
        )

        try:
            conventions = self.sonnet.reason(
                system=PromptLibrary.CONVENTION_LEARNER_SYSTEM,
                user=PromptLibrary.user_convention_learner(loaded),
                max_tokens=2048,
                temperature=0.2,
            )
        except Exception as exc:
            self.log.error("Convention learning failed: %s", exc)
            return ""

        self._cached = conventions.strip()
        self._cached_signature = signature
        return self._cached

    # ─────────────────────────────────────────────────────────────────────
    # Sample resolution
    # ─────────────────────────────────────────────────────────────────────
    def _resolve_samples(
        self, samples: Optional[Iterable[Union[Path, Dict[str, str]]]]
    ) -> tuple[List[Dict[str, str]], str]:
        """Resolve the sample chain. Returns (loaded_samples, cache_signature)."""
        # Explicit overrides win.
        if samples is not None:
            loaded = self._load_explicit(samples)
            sig = "explicit:" + "|".join(sorted(s["path"] for s in loaded))
            return loaded, sig

        # Local repo first (cheaper, no network, no auth).
        if self.cfg.has_local_repo:
            try:
                live = self._load_repo_samples()
            except Exception as exc:
                self.log.warning("Local repo sampling failed (%s) — falling back to next source", exc)
                live = []
            if live:
                sig = "local:" + "|".join(f"{s['path']}@{s.get('objectId', '')[:12]}" for s in live)
                return live, sig

        # Live Azure repo, when configured.
        if self.cfg.has_azure and self.cfg.azure_repo_name:
            try:
                live = self._load_repo_samples()
            except Exception as exc:
                self.log.warning("Live repo sampling failed (%s) — falling back to bundled samples", exc)
                live = []
            if live:
                sig = "repo:" + "|".join(f"{s['path']}@{s.get('objectId', '')[:8]}" for s in live)
                return live, sig

        # Bundled fallback.
        bundled = self._load_bundled()
        sig = "bundled:" + "|".join(s["path"] for s in bundled)
        return bundled, sig

    def _load_explicit(self, samples: Iterable[Union[Path, Dict[str, str]]]) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        for entry in samples:
            if isinstance(entry, dict):
                if entry.get("content"):
                    out.append({"path": str(entry.get("path", "?")), "content": str(entry["content"])})
                continue
            p = Path(entry)
            if not p.exists():
                continue
            try:
                out.append({"path": str(p), "content": p.read_text(encoding="utf-8")})
            except OSError as exc:
                self.log.debug("Could not read %s: %s", p, exc)
        return out

    def _load_bundled(self) -> List[Dict[str, str]]:
        if not _BUNDLED_SAMPLES_DIR.exists():
            return []
        out: List[Dict[str, str]] = []
        for path in sorted(_BUNDLED_SAMPLES_DIR.glob("*.java")):
            try:
                out.append({"path": str(path), "content": path.read_text(encoding="utf-8")})
            except OSError:
                pass
        return out

    # ─────────────────────────────────────────────────────────────────────
    # Live repo sampling
    # ─────────────────────────────────────────────────────────────────────
    def _ensure_repos(self):
        """Return the right read source: local-first, Azure second."""
        if self._repos is None:
            if self.cfg.has_local_repo:
                from apex.codegen.local_repo_source import LocalRepoSource
                self._repos = LocalRepoSource(self.cfg.local_repo_path)
                self.log.info("Using local repo source at %s", self.cfg.local_repo_path)
            else:
                from apex.ado.repos_client import ReposClient
                self._repos = ReposClient()
        return self._repos

    def _load_repo_samples(
        self,
        *,
        path_prefix: str = DEFAULT_REPO_PATH_PREFIX,
        budget: int = DEFAULT_SAMPLE_BUDGET,
        per_module_cap: int = DEFAULT_PER_MODULE_CAP,
        max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    ) -> List[Dict[str, str]]:
        """Pick a representative spread of Java test files from Azure Repos.

        Strategy:
          1. List all .java files under ``path_prefix``.
          2. Group by parent directory (proxy for module).
          3. Round-robin across modules so the sample isn't dominated by one.
          4. Skip files larger than ``max_file_size`` (huge test classes
             usually mean shared helpers, not idiomatic style).
          5. Cap at ``budget`` total files.
        """
        repos = self._ensure_repos()
        files = repos.list_files(path_prefix=path_prefix, extension=".java")
        if not files:
            return []

        # Filter and group.
        candidates: Dict[str, List[Dict[str, Any]]] = {}
        for f in files:
            path = f.get("path") or ""
            size = int(f.get("size") or 0)
            if not path.endswith("Test.java") and not path.endswith("Tests.java"):
                # Bias toward actual test classes; skip page objects, base helpers, etc.
                continue
            if size > max_file_size:
                continue
            module = _extract_module(path)
            candidates.setdefault(module, []).append(f)

        if not candidates:
            self.log.info("No suitable test classes found under %s (or all too large)", path_prefix)
            return []

        # Round-robin across modules.
        picked: List[Dict[str, Any]] = []
        modules = sorted(candidates.keys())
        idx_per_module = {m: 0 for m in modules}
        per_module_count = {m: 0 for m in modules}
        while len(picked) < budget:
            progressed = False
            for module in modules:
                if len(picked) >= budget:
                    break
                if per_module_count[module] >= per_module_cap:
                    continue
                bucket = candidates[module]
                idx = idx_per_module[module]
                if idx >= len(bucket):
                    continue
                picked.append(bucket[idx])
                idx_per_module[module] += 1
                per_module_count[module] += 1
                progressed = True
            if not progressed:
                break

        # Fetch contents.
        loaded: List[Dict[str, str]] = []
        for f in picked:
            path = f["path"]
            content = repos.get_file_content(path=path)
            if not content:
                continue
            loaded.append({"path": path, "content": content, "objectId": f.get("objectId", "")})
        self.log.info("Sampled %d Java test file(s) across %d module(s) from repo",
                      len(loaded), len({_extract_module(s['path']) for s in loaded}))
        return loaded


# Directories that act as "test container" parents — the next segment after
# any of these is the meaningful module label. NOTE: we deliberately do NOT
# include the generic ``test`` here because of standard Maven/Gradle layouts
# (``/src/test/java/...``), where ``test`` would shadow the real module dir.
_CONTAINER_DIRS = frozenset({
    "scripts", "tests", "specs", "features", "e2e", "integration", "system",
})


def _extract_module(path: str) -> str:
    """Extract a module label from a Java test file path.

    Strategy: walk the path RIGHT-to-LEFT looking for a "test container"
    directory (``scripts``, ``tests``, etc.). Take the first segment after
    that container as the module — closest-to-file wins, so business-area
    diversity (``bi``, ``rm``, …) shows through instead of
    collapsing to the package root.

    Examples:
        /src/test/java/com/example/app/scripts/bi/X.java       -> bi
        /src/test/java/com/example/app/scripts/rm/ui/X.java  -> rm
        /src/test/java/com/example/app/scripts/X.java          -> scripts
        /src/test/java/com/example/app/X.java                  -> app (fallback)
    """
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return path or "(root)"
    # Walk right-to-left, skipping the filename (last element).
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] not in _CONTAINER_DIRS:
            continue
        # Container found. If there's at least one segment between the
        # container and the file, that's our module. Otherwise the file
        # lives directly under the container — use the container name.
        if i + 1 < len(parts) - 1:
            return parts[i + 1]
        return parts[i]
    # No container in the path — use the immediate parent directory.
    return parts[-2]
