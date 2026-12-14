"""Azure Repos client — branch + file read/write via the REST API.

Read methods (used by ConventionLearner and RepoIndex):
  - list_files()         — recursive listing under a path prefix
  - get_file_content()   — fetch a file's raw text content

Write methods (used by IntegratorAgent.raise_pr):
  - get_repo_id()        — resolve AZURE_REPO_NAME to its repository id
  - get_branch_tip()     — read the latest commit on a branch
  - create_branch()      — create a branch from another's tip
  - commit_file()        — push a single file as a new commit on a branch
"""
from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional

from apex.ado._http import AdoSession
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


class ReposClient:
    """Subset of the Azure Repos REST API used by APEX."""

    def __init__(self) -> None:
        self.session = AdoSession()
        self.log = get_logger("ADO-REPOS")
        self._repo_id: Optional[str] = None

    # ─────────────────────────────────────────────────────────────────────
    @retry_api()
    def get_repo_id(self) -> str:
        if self._repo_id:
            return self._repo_id
        self.session.ensure()
        repo_name = self.session.cfg.azure_repo_name
        if not repo_name:
            raise RuntimeError("AZURE_REPO_NAME must be set in .env to use ReposClient")
        url = f"{self.session.base_url}/_apis/git/repositories/{repo_name}"
        params = {"api-version": self.session.api_version}
        resp = self.session.http().get(url, params=params, timeout=30)
        resp.raise_for_status()
        self._repo_id = resp.json()["id"]
        return self._repo_id

    @retry_api()
    def get_branch_tip(self, branch: str) -> str:
        repo_id = self.get_repo_id()
        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/refs"
        params = {"filter": f"heads/{branch}", "api-version": self.session.api_version}
        resp = self.session.http().get(url, params=params, timeout=30)
        resp.raise_for_status()
        refs = resp.json().get("value", [])
        if not refs:
            raise RuntimeError(f"Branch {branch!r} not found in repo {self.session.cfg.azure_repo_name}")
        return refs[0]["objectId"]

    @retry_api()
    def create_branch(self, *, new_branch: str, from_branch: Optional[str] = None) -> bool:
        """Create a branch from another branch's tip. Idempotent — re-creating
        an existing branch is a no-op."""
        repo_id = self.get_repo_id()
        source_branch = from_branch or self.session.cfg.azure_target_branch
        try:
            tip = self.get_branch_tip(source_branch)
        except Exception as exc:
            self.log.warning("Cannot read source branch tip %s: %s", source_branch, exc)
            return False

        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/refs"
        params = {"api-version": self.session.api_version}
        payload = [{
            "name": f"refs/heads/{new_branch}",
            "oldObjectId": "0000000000000000000000000000000000000000",
            "newObjectId": tip,
        }]
        resp = self.session.http().post(url, params=params, json=payload, timeout=30)
        if not resp.ok:
            # If the branch already exists we'll get a 409-ish response; tolerate it.
            self.log.info("create_branch %s returned %s — assuming already exists", new_branch, resp.status_code)
            return True
        self.log.info("Branch %s created from %s @ %s", new_branch, source_branch, tip[:8])
        return True

    @retry_api()
    def commit_file(
        self,
        *,
        branch: str,
        file_path: str,
        content: str,
        message: str,
        change_type: str = "add",
    ) -> bool:
        """Push a single text file as a new commit on the given branch.

        ``change_type`` is one of ``add`` | ``edit``; APEX defaults to ``add``
        because the generated test name encodes the session id and shouldn't
        collide with an existing file.
        """
        repo_id = self.get_repo_id()
        try:
            old_object_id = self.get_branch_tip(branch)
        except Exception:
            # Brand-new branch with no commits yet (rare via create_branch path).
            old_object_id = "0000000000000000000000000000000000000000"

        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/pushes"
        params = {"api-version": self.session.api_version}
        push = {
            "refUpdates": [{
                "name": f"refs/heads/{branch}",
                "oldObjectId": old_object_id,
            }],
            "commits": [{
                "comment": message,
                "changes": [{
                    "changeType": change_type,
                    "item": {"path": _normalise_path(file_path)},
                    "newContent": {
                        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                        "contentType": "base64encoded",
                    },
                }],
            }],
        }
        resp = self.session.http().post(url, params=params, json=push, timeout=30)
        if not resp.ok:
            self.log.warning("commit_file failed (%s): %s", resp.status_code, resp.text[:300])
            return False
        commit = resp.json().get("commits", [{}])[0]
        self.log.info("Committed %s on %s as %s", file_path, branch, commit.get("commitId", "")[:8])
        return True


    # ─────────────────────────────────────────────────────────────────────
    # Read APIs
    # ─────────────────────────────────────────────────────────────────────
    @retry_api()
    def list_files(
        self,
        *,
        path_prefix: str = "/",
        branch: Optional[str] = None,
        extension: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return file metadata under ``path_prefix`` recursively.

        Each item: ``{"path": "/...", "objectId": "...", "size": int, "isFolder": bool}``.
        Pass ``extension=".java"`` to filter to a single file type.
        """
        repo_id = self.get_repo_id()
        ref = branch or self.session.cfg.azure_target_branch
        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/items"
        params = {
            "scopePath": _normalise_path(path_prefix),
            "recursionLevel": "Full",
            "versionDescriptor.version": ref,
            "versionDescriptor.versionType": "branch",
            "api-version": self.session.api_version,
        }
        resp = self.session.http().get(url, params=params, timeout=30)
        if not resp.ok:
            self.log.warning("list_files failed (%s): %s", resp.status_code, resp.text[:200])
            return []
        items = resp.json().get("value", [])
        out: List[Dict[str, Any]] = []
        for item in items:
            if item.get("isFolder"):
                continue
            path = item.get("path", "")
            if extension and not path.lower().endswith(extension.lower()):
                continue
            out.append({
                "path": path,
                "objectId": item.get("objectId", ""),
                "commitId": item.get("commitId", ""),
                "size": int(item.get("size", 0) or 0),
                "isFolder": False,
            })
        return out

    @retry_api()
    def get_file_content(self, *, path: str, branch: Optional[str] = None) -> str:
        """Fetch a file's content as decoded UTF-8 text. Returns '' on failure."""
        repo_id = self.get_repo_id()
        ref = branch or self.session.cfg.azure_target_branch
        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/items"
        params = {
            "path": _normalise_path(path),
            "versionDescriptor.version": ref,
            "versionDescriptor.versionType": "branch",
            "includeContent": "true",
            "api-version": self.session.api_version,
        }
        # The Items API returns either JSON metadata-with-content or raw bytes
        # depending on the Accept header. We ask for plain text explicitly.
        resp = self.session.http().get(
            url,
            params=params,
            headers={"Accept": "text/plain"},
            timeout=30,
        )
        if not resp.ok:
            self.log.debug("get_file_content failed for %s: %s", path, resp.status_code)
            return ""
        return resp.text


def _normalise_path(path: str) -> str:
    if not path.startswith("/"):
        return "/" + path.lstrip("\\/")
    return path
