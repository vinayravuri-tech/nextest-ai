"""apex doctor — full health check across every APEX subsystem.

Runs ~12 probes in two phases:

  Phase 1 — fast checks (~2s total): file paths, env vars, optional deps
  Phase 2 — network/disk checks (~10s total): API pings, driver build,
            ChromaDB connect, embedder load, IDE discovery, DB config

Each probe returns a Status (OK / WARN / FAIL / SKIP) with a one-line
reason. The function returns a structured report so the CLI command + the
shell dashboard can both render it.

Exit code policy (used by the CLI wrapper):
  * 0 if no FAIL and at most a few WARNs
  * 1 if any FAIL on a CRITICAL subsystem (anthropic, drivers, repo)
  * 2 if any FAIL on a non-critical subsystem
"""
from __future__ import annotations

import importlib
import shutil
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from apex.config import get_config
from apex.utils.logger import get_logger


# Status codes — strings for trivially serialisable JSON.
STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"
STATUS_SKIP = "skip"


@dataclass
class ProbeResult:
    name: str
    category: str
    critical: bool
    status: str
    summary: str
    duration_ms: int = 0
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "critical": self.critical,
            "status": self.status,
            "summary": self.summary,
            "duration_ms": self.duration_ms,
            "details": dict(self.details),
        }


@dataclass
class DoctorReport:
    probes: List[ProbeResult] = field(default_factory=list)
    duration_ms: int = 0

    @property
    def has_fail(self) -> bool:
        return any(p.status == STATUS_FAIL for p in self.probes)

    @property
    def critical_fails(self) -> List[ProbeResult]:
        return [p for p in self.probes if p.status == STATUS_FAIL and p.critical]

    def exit_code(self) -> int:
        if self.critical_fails:
            return 1
        if self.has_fail:
            return 2
        return 0

    def to_dict(self) -> Dict[str, Any]:
        return {"probes": [p.to_dict() for p in self.probes],
                "duration_ms": self.duration_ms,
                "exit_code": self.exit_code()}


# ────────────────────────────────────────────────────────────────────────
# Probes
# ────────────────────────────────────────────────────────────────────────
def run_all() -> DoctorReport:
    """Run every probe in order. Probes are independent — one failure
    doesn't short-circuit the rest."""
    started = time.monotonic()
    report = DoctorReport()
    probes: List[Callable[[], ProbeResult]] = [
        _probe_python,
        _probe_config_required,
        _probe_anthropic_key_format,
        _probe_anthropic_live,
        _probe_product_credentials,
        _probe_tfs_reachable,
        _probe_local_repo,
        _probe_chromadb_running,
        _probe_embedder,
        _probe_driver_buildable,
        _probe_db_config,
        _probe_intellij,
        _probe_javac,
        _probe_output_dirs,
        _probe_optional_deps,
        _probe_security_passwords,
    ]
    for fn in probes:
        report.probes.append(_safe_run(fn))
    report.duration_ms = int((time.monotonic() - started) * 1000)
    return report


def _safe_run(fn: Callable[[], ProbeResult]) -> ProbeResult:
    started = time.monotonic()
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001
        result = ProbeResult(
            name=fn.__name__.replace("_probe_", ""),
            category="unknown",
            critical=False,
            status=STATUS_FAIL,
            summary=f"probe crashed: {exc.__class__.__name__}: {exc}",
        )
    result.duration_ms = int((time.monotonic() - started) * 1000)
    return result


def _probe_python() -> ProbeResult:
    import sys
    ver = ".".join(str(v) for v in sys.version_info[:3])
    status = STATUS_OK if sys.version_info >= (3, 9) else STATUS_FAIL
    return ProbeResult(
        name="python", category="runtime", critical=True,
        status=status,
        summary=f"Python {ver}{'  (need 3.9+)' if status == STATUS_FAIL else ''}",
        details={"version": ver},
    )


def _probe_config_required() -> ProbeResult:
    """Required env vars: ANTHROPIC_API_KEY. Everything else is optional."""
    try:
        cfg = get_config()
    except Exception as exc:
        return ProbeResult(
            name="config", category="config", critical=True,
            status=STATUS_FAIL, summary=str(exc),
        )
    return ProbeResult(
        name="config", category="config", critical=True,
        status=STATUS_OK,
        summary=f"loaded; product_url={cfg.product_url or '(unset)'}",
        details={
            "has_azure": cfg.has_azure,
            "has_local_repo": cfg.has_local_repo,
            "has_openai": cfg.has_openai,
            "has_gemini": cfg.has_gemini,
            "has_elevenlabs": cfg.has_elevenlabs,
        },
    )


def _probe_anthropic_key_format() -> ProbeResult:
    """Cheap format check before we burn a network call."""
    cfg = get_config()
    key = cfg.anthropic_api_key or ""
    if not key:
        return ProbeResult(
            name="anthropic_key", category="auth", critical=True,
            status=STATUS_FAIL, summary="ANTHROPIC_API_KEY is empty",
        )
    if not key.startswith("sk-ant-"):
        return ProbeResult(
            name="anthropic_key", category="auth", critical=True,
            status=STATUS_WARN, summary="key does not match expected 'sk-ant-' prefix",
        )
    return ProbeResult(
        name="anthropic_key", category="auth", critical=True,
        status=STATUS_OK, summary="key format OK",
    )


def _probe_anthropic_live() -> ProbeResult:
    """Smallest possible Haiku call to confirm the key works.

    Uses ``complete_text`` (not ``decide``) — we don't want a JSON-shape
    requirement leaking into the probe; the question is "does the key
    authenticate and the model answer", nothing more.
    """
    try:
        from apex.brain.claude_haiku import ClaudeHaikuClient
        client = ClaudeHaikuClient()
        resp = client.complete_text(
            system="Respond with only the two characters 'ok'.",
            user="ping",
            max_tokens=8,
        )
    except Exception as exc:
        return ProbeResult(
            name="anthropic_live", category="auth", critical=True,
            status=STATUS_FAIL,
            summary=f"{exc.__class__.__name__}: {str(exc)[:160]}",
        )
    return ProbeResult(
        name="anthropic_live", category="auth", critical=True,
        status=STATUS_OK, summary="round-trip succeeded",
        details={"response_sample": str(resp)[:80]},
    )


def _probe_product_credentials() -> ProbeResult:
    """Verify APEX_USERNAME / APEX_PASSWORD are set when a product URL is configured.

    The #1 way to silently waste a 3-minute run is to have ``APEX_PRODUCT_URL``
    set but ``APEX_USERNAME`` empty — login is skipped, every step runs
    against an unauthenticated page, every step fails. We surface this on
    boot so it's obvious BEFORE you hit Run.
    """
    cfg = get_config()
    if not cfg.product_url:
        return ProbeResult(
            name="product_creds", category="auth", critical=False,
            status=STATUS_SKIP,
            summary="APEX_PRODUCT_URL not set (running against a hosted product is optional)",
        )
    missing = []
    if not cfg.product_username:
        missing.append("APEX_USERNAME")
    if not cfg.product_password:
        missing.append("APEX_PASSWORD")
    if missing:
        return ProbeResult(
            name="product_creds", category="auth", critical=True,
            status=STATUS_FAIL,
            summary=(f"missing {', '.join(missing)} — login will be skipped and "
                     "every step will fail against the login page. Set in apex/.env"),
            details={"missing": missing, "product_url": cfg.product_url},
        )
    return ProbeResult(
        name="product_creds", category="auth", critical=False,
        status=STATUS_OK,
        summary=f"creds set for {cfg.product_username}@{cfg.product_url[:60]}",
    )


def _probe_tfs_reachable() -> ProbeResult:
    """Ping the TFS server fast; this is the #1 environmental gotcha for demos."""
    cfg = get_config()
    if not cfg.has_azure:
        return ProbeResult(
            name="tfs", category="repo", critical=False,
            status=STATUS_SKIP, summary="AZURE_BASE_URL/PAT not configured",
        )
    base = (cfg.azure_base_url or "").rstrip("/")
    if not base:
        return ProbeResult(
            name="tfs", category="repo", critical=False,
            status=STATUS_SKIP, summary="AZURE_BASE_URL not set",
        )
    import socket
    from urllib.parse import urlparse
    parsed = urlparse(base)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return ProbeResult(
            name="tfs", category="repo", critical=False,
            status=STATUS_WARN, summary=f"could not parse host from {base!r}",
        )
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(4.0)
            ok = s.connect_ex((host, port)) == 0
    except OSError as exc:
        return ProbeResult(
            name="tfs", category="repo", critical=False,
            status=STATUS_WARN, summary=f"{host}:{port} unreachable: {exc}",
        )
    if not ok:
        return ProbeResult(
            name="tfs", category="repo", critical=False,
            status=STATUS_WARN,
            summary=(f"{host}:{port} not reachable — VPN may be down or corp blocking. "
                     "apex run --testcase X will auto-fall back to goal-synthesis."),
        )
    return ProbeResult(
        name="tfs", category="repo", critical=False,
        status=STATUS_OK, summary=f"{host}:{port} reachable",
    )


def _probe_local_repo() -> ProbeResult:
    cfg = get_config()
    if not cfg.has_local_repo:
        return ProbeResult(
            name="local_repo", category="repo", critical=False,
            status=STATUS_SKIP, summary="APEX_LOCAL_REPO_PATH not set",
        )
    repo = Path(cfg.local_repo_path)
    expected = {
        "src/test/java": repo / "src/test/java",
        "src/test/resources/env": repo / "src/test/resources/env",
        "src/test/resources/queries": repo / "src/test/resources/queries",
    }
    missing = [name for name, p in expected.items() if not p.exists()]
    if missing:
        return ProbeResult(
            name="local_repo", category="repo", critical=False,
            status=STATUS_WARN,
            summary=f"repo at {repo} missing expected dirs: {missing}",
        )
    return ProbeResult(
        name="local_repo", category="repo", critical=False,
        status=STATUS_OK,
        summary=f"{repo} has expected layout",
    )


def _probe_chromadb_running() -> ProbeResult:
    cfg = get_config()
    host, port = cfg.chromadb_host, cfg.chromadb_port
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            ok = s.connect_ex((host, port)) == 0
    except OSError as exc:
        return ProbeResult(
            name="chromadb", category="memory", critical=False,
            status=STATUS_WARN, summary=f"{host}:{port} unreachable: {exc}",
        )
    if not ok:
        return ProbeResult(
            name="chromadb", category="memory", critical=False,
            status=STATUS_WARN,
            summary=f"no service listening on {host}:{port} (memory will use in-process fallback)",
        )
    return ProbeResult(
        name="chromadb", category="memory", critical=False,
        status=STATUS_OK, summary=f"listening on {host}:{port}",
    )


def _probe_embedder() -> ProbeResult:
    """Report which embedder provider will be selected, and why.

    The selection logic lives in ``EmbeddingClient._select_provider``.
    We instantiate one here just to peek at the choice — construction
    is cheap (no model load, no API call).
    """
    try:
        from apex.memory.embedding_client import EmbeddingClient
        client = EmbeddingClient()
        info = client.describe()
    except Exception as exc:
        return ProbeResult(
            name="embedder", category="memory", critical=False,
            status=STATUS_FAIL, summary=f"embedder construction failed: {exc}",
        )

    prov = info.get("provider", "?")
    dim = info.get("dimension", 0)
    if prov == EmbeddingClient.PROVIDER_OPENAI:
        return ProbeResult(
            name="embedder", category="memory", critical=False,
            status=STATUS_OK,
            summary=f"OpenAI text-embedding-3-small (dim={dim})",
            details=info,
        )
    if prov == EmbeddingClient.PROVIDER_LOCAL:
        return ProbeResult(
            name="embedder", category="memory", critical=False,
            status=STATUS_OK,
            summary=f"sentence-transformers (local cache, dim={dim}) — HF firewall avoided",
            details=info,
        )
    if prov == EmbeddingClient.PROVIDER_LEXICAL:
        return ProbeResult(
            name="embedder", category="memory", critical=False,
            status=STATUS_WARN,
            summary=(f"lexical TF-IDF fallback (dim={dim}) — no OPENAI_API_KEY and no "
                     "cached HF model. Semantic retrieval is OFF; keyword match only. "
                     "Set OPENAI_API_KEY or APEX_EMBEDDING_MODEL_PATH for better quality."),
            details=info,
        )
    return ProbeResult(
        name="embedder", category="memory", critical=False,
        status=STATUS_FAIL,
        summary=f"no embedder available (provider={prov!r})",
        details=info,
    )


def _probe_driver_buildable() -> ProbeResult:
    """We don't spin Chrome up here — just check the driver-manager wheel
    and confirm chrome.exe is in a sensible place."""
    try:
        importlib.import_module("selenium")
        importlib.import_module("webdriver_manager.chrome")
    except ImportError as exc:
        return ProbeResult(
            name="driver", category="browser", critical=True,
            status=STATUS_FAIL, summary=f"selenium/webdriver_manager missing: {exc}",
        )
    # Chrome binary detection (Windows-typical paths).
    chrome_paths = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]
    chrome = next((p for p in chrome_paths if p.exists()), None)
    if not chrome:
        return ProbeResult(
            name="driver", category="browser", critical=True,
            status=STATUS_WARN,
            summary="selenium installed but Chrome not found at default paths",
        )
    return ProbeResult(
        name="driver", category="browser", critical=True,
        status=STATUS_OK,
        summary=f"selenium ready; Chrome at {chrome}",
    )


def _probe_db_config() -> ProbeResult:
    try:
        from apex.codegen.db_config import DBConfig
        cfg = DBConfig.discover()
    except Exception as exc:
        return ProbeResult(
            name="db_config", category="db", critical=False,
            status=STATUS_WARN, summary=f"DBConfig load failed: {exc}",
        )
    if not cfg.connections:
        return ProbeResult(
            name="db_config", category="db", critical=False,
            status=STATUS_WARN, summary="DBConfig loaded but 0 JdbcTemplate beans found",
        )
    by_engine: Dict[str, int] = {}
    for c in cfg.connections.values():
        by_engine[c.engine] = by_engine.get(c.engine, 0) + 1
    summary = (
        f"{len(cfg.connections)} templates, {len(cfg.queries)} queries  "
        + ", ".join(f"{eng}={n}" for eng, n in sorted(by_engine.items()))
    )
    return ProbeResult(
        name="db_config", category="db", critical=False,
        status=STATUS_OK, summary=summary,
        details={"templates": len(cfg.connections), "queries": len(cfg.queries),
                 "by_engine": by_engine},
    )


def _probe_intellij() -> ProbeResult:
    try:
        from apex.integration.intellij_launcher import find_intellij
        exe = find_intellij()
    except Exception as exc:
        return ProbeResult(
            name="intellij", category="ide", critical=False,
            status=STATUS_WARN, summary=f"finder crashed: {exc}",
        )
    if not exe:
        return ProbeResult(
            name="intellij", category="ide", critical=False,
            status=STATUS_WARN, summary="IntelliJ not found (set APEX_IDEA_EXE)",
        )
    return ProbeResult(
        name="intellij", category="ide", critical=False,
        status=STATUS_OK, summary=str(exe),
    )


def _probe_javac() -> ProbeResult:
    javac = shutil.which("javac")
    if not javac:
        return ProbeResult(
            name="javac", category="quality", critical=False,
            status=STATUS_WARN,
            summary="javac not on PATH — compile gate will be skipped",
        )
    return ProbeResult(
        name="javac", category="quality", critical=False,
        status=STATUS_OK, summary=javac,
    )


def _probe_output_dirs() -> ProbeResult:
    cfg = get_config()
    dirs = [cfg.reports_dir, cfg.screenshots_dir, cfg.videos_dir, cfg.generated_dir]
    unwritable = []
    for d in dirs:
        try:
            d.mkdir(parents=True, exist_ok=True)
            test = d / ".apex-doctor-write-test"
            test.write_text("ok", encoding="utf-8")
            test.unlink()
        except OSError as exc:
            unwritable.append(f"{d}: {exc}")
    if unwritable:
        return ProbeResult(
            name="output_dirs", category="io", critical=True,
            status=STATUS_FAIL,
            summary=f"{len(unwritable)} unwritable dirs: " + "; ".join(unwritable[:2]),
        )
    return ProbeResult(
        name="output_dirs", category="io", critical=True,
        status=STATUS_OK, summary=f"{len(dirs)} dirs writable",
    )


def _probe_optional_deps() -> ProbeResult:
    """Soft deps — psycopg2, pymssql, pystray, fastapi, etc."""
    optional = {
        "psycopg2": "DB executor (postgres)",
        "pymssql": "DB executor (mssql)",
        "pystray": "shell tray icon",
        "fastapi": "shell web UI",
        "uvicorn": "shell web UI server",
        "keyboard": "shell global hotkey",
    }
    missing = []
    present = []
    for mod, label in optional.items():
        try:
            importlib.import_module(mod)
            present.append(mod)
        except ImportError:
            missing.append(f"{mod} ({label})")
    if missing:
        return ProbeResult(
            name="optional_deps", category="deps", critical=False,
            status=STATUS_WARN,
            summary=f"missing: {', '.join(missing)}",
            details={"present": present, "missing": missing},
        )
    return ProbeResult(
        name="optional_deps", category="deps", critical=False,
        status=STATUS_OK,
        summary=f"all {len(optional)} optional packages present",
    )


def _probe_security_passwords() -> ProbeResult:
    """Surface plaintext passwords in the team repo's spring-beans.xml."""
    try:
        from apex.codegen.db_config import DBConfig
        cfg = DBConfig.discover()
    except Exception:
        return ProbeResult(
            name="security_passwords", category="security", critical=False,
            status=STATUS_SKIP, summary="DBConfig not loadable",
        )
    plaintext_count = sum(1 for c in cfg.connections.values() if c.password)
    if plaintext_count > 0:
        return ProbeResult(
            name="security_passwords", category="security", critical=False,
            status=STATUS_WARN,
            summary=(f"{plaintext_count} data sources have plaintext passwords in XML; "
                     "set APEX_DB_PASSWORDS_FROM_ENV=true and provide env-var overrides"),
            details={"plaintext_count": plaintext_count},
        )
    return ProbeResult(
        name="security_passwords", category="security", critical=False,
        status=STATUS_OK, summary="no plaintext passwords detected",
    )
