"""Shared Azure DevOps REST helpers (auth, base URL, JSON-patch dispatch).

Kept private (underscore prefix) — every public ado client uses this.
"""
from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional

import requests

from apex.config import get_config


class AzureNotConfiguredError(RuntimeError):
    """Raised when an Azure operation is called without the required credentials."""


API_VERSION = "7.1"
API_VERSION_PREVIEW = "7.1-preview.1"


class AdoSession:
    """Cached HTTP session for Azure DevOps REST calls."""

    def __init__(self) -> None:
        self.cfg = get_config()
        self._session: Optional[requests.Session] = None

    def ensure(self) -> "AdoSession":
        if not self.cfg.has_azure:
            raise AzureNotConfiguredError(
                "Azure DevOps not configured. Set AZURE_PAT and AZURE_PROJECT, plus either "
                "AZURE_ORG (cloud) or AZURE_BASE_URL (on-prem TFS) in .env."
            )
        return self

    @property
    def base_url(self) -> str:
        return f"{self.cfg.azure_base}/{self.cfg.azure_project}"

    @property
    def base_url_no_project(self) -> str:
        return self.cfg.azure_base

    @property
    def api_version(self) -> str:
        return self.cfg.azure_api_version

    def http(self) -> requests.Session:
        if self._session is None:
            self.ensure()
            session = requests.Session()
            token = base64.b64encode(f":{self.cfg.azure_pat}".encode("utf-8")).decode("ascii")
            session.headers.update({
                "Authorization": f"Basic {token}",
                "Accept": "application/json",
            })
            self._session = session
        return self._session


def json_patch(values: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pass-through helper that documents we're using JSON-Patch operations."""
    return values
