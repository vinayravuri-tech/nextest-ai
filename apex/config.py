"""APEX configuration.

Loads settings from environment variables (via a .env file when present),
validates them lazily, and exposes a typed singleton via ``get_config()``.

Only ``ANTHROPIC_API_KEY`` is strictly required for the Phase 1 + 2 demo.
Everything else is optional and the agents that depend on it should check
the relevant attribute and degrade gracefully.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent

# Load .env once at import time. We try several plausible locations because
# users may put the file in apex/, the parent project directory, or their cwd.
# Subsequent ``get_config()`` calls reuse the cached singleton. Tests can call
# ``reset_config()`` to force a reload.
for _candidate in (
    REPO_ROOT / ".env",            # apex/.env  (preferred)
    REPO_ROOT.parent / ".env",     # parent dir, e.g. ../.env
    Path.cwd() / ".env",           # current working directory
):
    if _candidate.exists():
        load_dotenv(_candidate, override=False)
        break
del _candidate


def _env(key: str, default: Optional[str] = None) -> Optional[str]:
    val = os.getenv(key, default)
    if val is None:
        return None
    val = val.strip()
    return val or default


def _env_bool(key: str, default: bool = False) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Environment variable {key!r} must be an int, got {raw!r}") from exc


def _resolve_local_repo(raw: Optional[str]) -> Optional[Path]:
    """Resolve APEX_LOCAL_REPO_PATH to an absolute Path, or None if unset.

    We deliberately do NOT create the directory: this is a path the user
    points us AT, not one APEX manages.
    """
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (REPO_ROOT.parent / p).resolve()


def _resolve_dir(rel: str, default_rel: str) -> Path:
    raw = (rel or default_rel).strip()
    p = Path(raw)
    if not p.is_absolute():
        p = REPO_ROOT / p
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass(frozen=True)
class ApexConfig:
    """Immutable, validated APEX configuration."""

    # ── Anthropic ───────────────────────────────────────────────────────
    anthropic_api_key: str
    model_sonnet: str
    model_haiku: str
    model_vision: str

    # ── OpenAI ──────────────────────────────────────────────────────────
    openai_api_key: Optional[str]

    # ── Google Gemini ───────────────────────────────────────────────────
    google_api_key: Optional[str]
    model_gemini: str

    # ── ElevenLabs ──────────────────────────────────────────────────────
    elevenlabs_api_key: Optional[str]
    elevenlabs_voice_id: Optional[str]

    # ── Product Under Test ──────────────────────────────────────────────
    product_url: Optional[str]
    product_username: Optional[str]
    product_password: Optional[str]

    # ── Azure DevOps ────────────────────────────────────────────────────
    # Cloud (Services) usage: set AZURE_ORG and leave AZURE_BASE_URL blank.
    # On-prem (Server / TFS) usage: set AZURE_BASE_URL to
    # ``https://<server>/tfs/<collection>`` and leave AZURE_ORG blank.
    azure_org: Optional[str]
    azure_base_url: Optional[str]
    azure_project: Optional[str]
    azure_repo_name: Optional[str]
    azure_pat: Optional[str]
    azure_target_branch: str
    azure_api_version: str

    # ── Local automation repo (alternative to Azure for read paths) ─────
    local_repo_path: Optional[Path]

    # ── ChromaDB ────────────────────────────────────────────────────────
    chromadb_host: str
    chromadb_port: int

    # ── Runtime ─────────────────────────────────────────────────────────
    headless: bool
    reports_dir: Path
    screenshots_dir: Path
    videos_dir: Path
    generated_dir: Path
    fixtures_dir: Path
    nightly_cron: str
    max_steps: int
    screenshot_delay_ms: int
    voice_enabled: bool

    # ── Adversary interlock ─────────────────────────────────────────────
    adversary_allowed: bool

    # ── Derived helpers ─────────────────────────────────────────────────
    @property
    def has_azure(self) -> bool:
        target = bool(self.azure_org or self.azure_base_url)
        return target and bool(self.azure_project and self.azure_pat)

    @property
    def azure_base(self) -> str:
        """Resolve the base URL up to (but not including) the project segment.

        Cloud  : https://dev.azure.com/<org>
        On-prem: <whatever the user configured in AZURE_BASE_URL>
        """
        if self.azure_base_url:
            return self.azure_base_url.rstrip("/")
        if self.azure_org:
            return f"https://dev.azure.com/{self.azure_org}"
        raise RuntimeError("Neither AZURE_ORG nor AZURE_BASE_URL is set")

    @property
    def has_local_repo(self) -> bool:
        return bool(self.local_repo_path) and self.local_repo_path.exists()

    @property
    def has_openai(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def has_gemini(self) -> bool:
        return bool(self.google_api_key)

    @property
    def has_elevenlabs(self) -> bool:
        return bool(self.elevenlabs_api_key)

    def adversary_target_is_prod(self) -> bool:
        url = (self.product_url or "").lower()
        return "prod" in url and "preprod" not in url and "non-prod" not in url

    @classmethod
    def from_env(cls) -> "ApexConfig":
        api_key = _env("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is required. Copy .env.example to .env and fill it in."
            )

        return cls(
            anthropic_api_key=api_key,
            model_sonnet=_env("APEX_MODEL_SONNET", "claude-sonnet-4-6"),
            model_haiku=_env("APEX_MODEL_HAIKU", "claude-haiku-4-5"),
            model_vision=_env("APEX_MODEL_VISION", "claude-sonnet-4-6"),
            openai_api_key=_env("OPENAI_API_KEY"),
            google_api_key=_env("GOOGLE_API_KEY"),
            model_gemini=_env("APEX_MODEL_GEMINI", "gemini-2.0-flash-exp"),
            elevenlabs_api_key=_env("ELEVENLABS_API_KEY"),
            elevenlabs_voice_id=_env("ELEVENLABS_VOICE_ID"),
            product_url=_env("APEX_PRODUCT_URL"),
            product_username=_env("APEX_USERNAME"),
            product_password=_env("APEX_PASSWORD"),
            azure_org=_env("AZURE_ORG"),
            azure_base_url=_env("AZURE_BASE_URL"),
            azure_project=_env("AZURE_PROJECT"),
            azure_repo_name=_env("AZURE_REPO_NAME"),
            azure_pat=_env("AZURE_PAT"),
            azure_target_branch=_env("AZURE_TARGET_BRANCH", "main"),
            azure_api_version=_env("AZURE_API_VERSION", "7.1"),
            local_repo_path=_resolve_local_repo(_env("APEX_LOCAL_REPO_PATH")),
            chromadb_host=_env("CHROMADB_HOST", "localhost"),
            chromadb_port=_env_int("CHROMADB_PORT", 8000),
            headless=_env_bool("APEX_HEADLESS", False),
            reports_dir=_resolve_dir(_env("APEX_REPORTS_DIR", "output/reports"), "output/reports"),
            screenshots_dir=_resolve_dir(_env("APEX_SCREENSHOTS_DIR", "output/screenshots"), "output/screenshots"),
            videos_dir=_resolve_dir(_env("APEX_VIDEOS_DIR", "output/videos"), "output/videos"),
            generated_dir=_resolve_dir(_env("APEX_GENERATED_DIR", "output/generated"), "output/generated"),
            fixtures_dir=_resolve_dir(_env("APEX_FIXTURES_DIR", "fixtures"), "fixtures"),
            nightly_cron=_env("APEX_NIGHTLY_CRON", "0 0 * * *"),
            max_steps=_env_int("APEX_MAX_STEPS", 40),
            screenshot_delay_ms=_env_int("APEX_SCREENSHOT_DELAY_MS", 500),
            voice_enabled=_env_bool("APEX_VOICE_ENABLED", False),
            adversary_allowed=_env_bool("APEX_ADVERSARY_ALLOWED", False),
        )


_config: Optional[ApexConfig] = None


def get_config() -> ApexConfig:
    """Return the cached APEX config, building it on first call."""
    global _config
    if _config is None:
        _config = ApexConfig.from_env()
    return _config


def reset_config() -> None:
    """Drop the cached config so the next ``get_config()`` rebuilds. For tests."""
    global _config
    _config = None
