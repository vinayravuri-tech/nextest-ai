"""PageObjectIndex — parse, embed, and retrieve Page Object classes from the repo.

What it does
------------
1. Walks every ``*Page.java`` under the configured repo (local-first, Azure
   second). For each, regex-parses out:
     - package + class name + parent class
     - ``@FindBy(css|xpath|id|name|className|tagName|linkText|...)`` annotations
       paired with their ``WebElement`` / ``List<WebElement>`` field names
     - public method signatures (return type, name, parameters)
     - the class-level JavaDoc, if present
2. Embeds a representative text per Page Object into Chroma collection
   ``apex_page_objects``. The embedding text mixes the class name, JavaDoc,
   the visible labels embedded in selectors, the field names, and the method
   names — so a semantic query like "log in to YsConfig" lands on
   ``LoginPage`` / ``YsConfigLoginPage`` cleanly.
3. Exposes ``retrieve_relevant(query, n=3)`` which returns full ``PageObject``
   dataclasses (NOT just selector strings) so callers can:
     - use the team's canonical ``@FindBy`` locators in SmartLocator, AND
     - feed the public method signatures to Sonnet for PO-first code-gen.

Incremental indexing: a ``pom_index_state.json`` file maps path → objectId
(mtime+size for local, git SHA for Azure). Re-running ``index_if_stale()``
only re-embeds files that changed since last run.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from apex.config import get_config
from apex.memory.chroma_store import ChromaStore
from apex.memory.embedding_client import EmbeddingClient
from apex.utils.logger import get_logger


# Chroma collection name. Defined here to keep the storage layer agnostic
# of code-gen concerns — `ChromaStore.PAGE_OBJECTS` is the canonical handle.
COLLECTION = "apex_page_objects"

# Filename pattern + path-prefix defaults. Override via index_if_stale args.
DEFAULT_PATH_PREFIX = "/src/test/java"
INDEX_STATE_FILE = "pom_index_state.json"

# Product-domain acronyms.
# General-purpose embedders (all-MiniLM-L6-v2) treat acronyms as opaque
# tokens, so "RM" doesn't sit near "Revenue Management" in vector space.
# We bridge the gap by APPENDING the expansion to queries before embedding,
# so "Click on RM tile" becomes "Click on RM tile (Revenue Management)"
# at retrieval time and lands near the right page objects.
#
# Replace these with your own product's acronyms. Lower-cased keys; matching
# is case-insensitive and word-boundary aware.
DOMAIN_ACRONYMS: Dict[str, str] = {
    "rm": "Revenue Management",
    "bi": "Business Intelligence",
    "ma": "Market Analytics",
    "pa": "Performance Analytics",
    "mtm": "Month to Month",
}

_ACRONYM_TOKEN_RE = re.compile(r"\b([A-Za-z]{2,8})\b")


def _expand_acronyms(text: str) -> str:
    """Append domain expansions for any acronyms in ``text``.

    The original text is preserved so exact-match retrieval still works;
    the expansion just adds semantic signal for the embedder.
    """
    if not text:
        return text
    extras: List[str] = []
    seen_keys: set = set()
    for m in _ACRONYM_TOKEN_RE.finditer(text):
        key = m.group(1).lower()
        if key in DOMAIN_ACRONYMS and key not in seen_keys:
            extras.append(f"{m.group(1)} ({DOMAIN_ACRONYMS[key]})")
            seen_keys.add(key)
    if not extras:
        return text
    return text + " | " + " | ".join(extras)


# ────────────────────────────────────────────────────────────────────────
# Data model
# ────────────────────────────────────────────────────────────────────────
@dataclass
class PageObjectField:
    """A single @FindBy-annotated locator field."""
    name: str
    strategy: str          # css | xpath | id | name | className | tagName | linkText | partialLinkText
    selector: str
    visibility: str = ""   # public | private | protected | "" (default)
    is_list: bool = False  # WebElement vs List<WebElement>


@dataclass
class PageObjectMethod:
    """A public method exposed by the Page Object."""
    name: str
    return_type: str
    params: List[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        params_str = ", ".join(self.params) if self.params else ""
        return f"{self.return_type} {self.name}({params_str})"


@dataclass
class PageObject:
    """A parsed Page Object class."""
    file_path: str
    package: str
    class_name: str
    extends: str = ""
    javadoc: str = ""
    fields: List[PageObjectField] = field(default_factory=list)
    methods: List[PageObjectMethod] = field(default_factory=list)

    @property
    def fqn(self) -> str:
        return f"{self.package}.{self.class_name}" if self.package else self.class_name

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "package": self.package,
            "class_name": self.class_name,
            "extends": self.extends,
            "javadoc": self.javadoc,
            "fields": [
                {"name": f.name, "strategy": f.strategy, "selector": f.selector,
                 "visibility": f.visibility, "is_list": f.is_list}
                for f in self.fields
            ],
            "methods": [
                {"name": m.name, "return_type": m.return_type, "params": m.params}
                for m in self.methods
            ],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PageObject":
        return cls(
            file_path=str(data.get("file_path", "")),
            package=str(data.get("package", "")),
            class_name=str(data.get("class_name", "")),
            extends=str(data.get("extends", "")),
            javadoc=str(data.get("javadoc", "")),
            fields=[
                PageObjectField(
                    name=str(f.get("name", "")),
                    strategy=str(f.get("strategy", "")),
                    selector=str(f.get("selector", "")),
                    visibility=str(f.get("visibility", "")),
                    is_list=bool(f.get("is_list", False)),
                )
                for f in (data.get("fields") or [])
            ],
            methods=[
                PageObjectMethod(
                    name=str(m.get("name", "")),
                    return_type=str(m.get("return_type", "")),
                    params=list(m.get("params") or []),
                )
                for m in (data.get("methods") or [])
            ],
        )


# ────────────────────────────────────────────────────────────────────────
# Parser
# ────────────────────────────────────────────────────────────────────────
_PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)

_CLASS_RE = re.compile(
    r"public\s+(?:abstract\s+|final\s+)?class\s+(\w+)(?:\s+extends\s+([\w.<>]+))?",
)

# @FindBy(css = "..."), @FindBy(xpath = "..."), @FindBy(id = "..."), etc.
# Tolerates whitespace, multiple lines between annotation and field, modifiers
# (public/private/protected), and List<WebElement>.
_FINDBY_RE = re.compile(
    r"""
    @FindBy\s*\(\s*
        (?P<strategy>\w+)
        \s*=\s*
        (?P<quote>['"])(?P<selector>(?:(?!(?P=quote)).)*)(?P=quote)
    \s*\)
    \s*
    (?P<vis>public|private|protected)?
    \s*
    (?:static\s+|final\s+)*
    (?:List\s*<\s*WebElement\s*>|WebElement)
    \s+
    (?P<name>\w+)
    \s*;
    """,
    re.VERBOSE | re.DOTALL,
)

# `public void clickRenewalButton()` / `public WebElement getMenu(...)` / `public List<WebElement> getRows()`
_PUBLIC_METHOD_RE = re.compile(
    r"""
    \bpublic\s+
    (?P<ret>(?:[\w<>,\s\[\]]+?))
    \s+
    (?P<name>\w+)
    \s*\(
    (?P<params>[^)]*)
    \)
    \s*
    (?:throws\s+[\w,\s.]+)?
    \s*\{
    """,
    re.VERBOSE,
)

_JAVADOC_RE = re.compile(r"/\*\*(.*?)\*/", re.DOTALL)


def parse_page_object(source: str, *, file_path: str) -> Optional[PageObject]:
    """Regex-parse a Java source file into a PageObject. Returns None if it
    isn't a parseable Page Object (no public class declaration found)."""
    if not source:
        return None
    pkg_m = _PACKAGE_RE.search(source)
    cls_m = _CLASS_RE.search(source)
    if not cls_m:
        return None

    package = pkg_m.group(1) if pkg_m else ""
    class_name = cls_m.group(1)
    extends = cls_m.group(2) or ""

    # Class-level JavaDoc: the LAST /** ... */ before the class declaration.
    class_pos = cls_m.start()
    class_javadoc = ""
    for jm in _JAVADOC_RE.finditer(source, 0, class_pos):
        body = jm.group(1)
        # Strip leading "* " / "*" on each line.
        body = re.sub(r"^[ \t]*\*[ \t]?", "", body, flags=re.MULTILINE).strip()
        class_javadoc = body  # last match wins (the one closest to the class)

    fields: List[PageObjectField] = []
    for fm in _FINDBY_RE.finditer(source):
        strategy = fm.group("strategy").strip()
        selector = fm.group("selector").strip()
        name = fm.group("name")
        visibility = (fm.group("vis") or "").strip()
        is_list = "List" in source[fm.start():fm.end()]
        # Skip degenerate matches (rare but possible if quoting is exotic).
        if not name or not selector:
            continue
        fields.append(PageObjectField(
            name=name,
            strategy=strategy,
            selector=selector,
            visibility=visibility,
            is_list=is_list,
        ))

    methods: List[PageObjectMethod] = []
    for mm in _PUBLIC_METHOD_RE.finditer(source):
        ret = mm.group("ret").strip()
        # Skip if the captured "return type" is actually a Java keyword that
        # snuck in (e.g. "static" by itself). Real types have an uppercase
        # first letter for the rightmost token, OR are a primitive.
        ret_tokens = ret.split()
        if not ret_tokens:
            continue
        last = ret_tokens[-1]
        if last in {"class", "interface", "enum"}:
            continue  # `public class Foo {` — not a method
        name = mm.group("name")
        # The class name appears as a "method" because of the class-decl regex
        # overlap; skip it.
        if name == class_name:
            continue
        params_raw = mm.group("params").strip()
        params: List[str] = []
        if params_raw:
            params = [p.strip() for p in params_raw.split(",") if p.strip()]
        methods.append(PageObjectMethod(name=name, return_type=ret, params=params))

    return PageObject(
        file_path=file_path,
        package=package,
        class_name=class_name,
        extends=extends,
        javadoc=class_javadoc,
        fields=fields,
        methods=methods,
    )


# ────────────────────────────────────────────────────────────────────────
# Index
# ────────────────────────────────────────────────────────────────────────
class PageObjectIndex:
    """Builds and queries the page-object collection in Chroma."""

    def __init__(
        self,
        *,
        embedder: Optional[EmbeddingClient] = None,
        store: Optional[ChromaStore] = None,
        repos_client: Optional[object] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("CODER-POM")
        self.embedder = embedder or EmbeddingClient()
        self.store = store or ChromaStore(embedder=self.embedder)
        self._repos = repos_client
        self._state_path = Path(self.cfg.reports_dir).parent / "models" / INDEX_STATE_FILE

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        has_source = self.cfg.has_local_repo or (
            self.cfg.has_azure and bool(self.cfg.azure_repo_name)
        )
        return has_source and self.embedder.available and self.store.available

    def _ensure_repos(self):
        if self._repos is None:
            if self.cfg.has_local_repo:
                from apex.codegen.local_repo_source import LocalRepoSource
                self._repos = LocalRepoSource(self.cfg.local_repo_path)
            else:
                from apex.ado.repos_client import ReposClient
                self._repos = ReposClient()
        return self._repos

    # ─────────────────────────────────────────────────────────────────────
    # Indexing
    # ─────────────────────────────────────────────────────────────────────
    def index_if_stale(self, *, path_prefix: str = DEFAULT_PATH_PREFIX, force: bool = False) -> int:
        """Walk the repo, parse every ``*Page.java``, embed into Chroma.

        Returns the number of Page Objects (re-)embedded.
        Files with identical objectId since last index are skipped.
        """
        if not self.available:
            self.log.info(
                "PageObjectIndex unavailable (local=%s azure=%s embedder=%s chroma=%s)",
                self.cfg.has_local_repo, self.cfg.has_azure,
                self.embedder.available, self.store.available,
            )
            return 0

        repos = self._ensure_repos()
        try:
            files = repos.list_files(path_prefix=path_prefix, extension=".java")
        except Exception as exc:
            self.log.warning("Page-object listing failed: %s", exc)
            return 0
        # Filter to *Page.java files (the team's PO naming convention).
        page_files = [f for f in files if (f.get("path") or "").endswith("Page.java")]
        if not page_files:
            self.log.info("No *Page.java files found under %s", path_prefix)
            return 0

        state = {} if force else self._load_state()
        to_index: List[Dict[str, Any]] = []
        for f in page_files:
            path = f.get("path", "")
            obj_id = f.get("objectId", "")
            if state.get(path) == obj_id:
                continue
            to_index.append(f)

        if not to_index:
            self.log.info("PageObjectIndex up to date (%d *Page.java files, no changes)", len(page_files))
            return 0

        self.log.info("Parsing + indexing %d Page Object file(s) (of %d total *Page.java)...",
                      len(to_index), len(page_files))

        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        new_state = dict(state)
        parsed_count = 0
        skipped_count = 0

        for f in to_index:
            path = f["path"]
            obj_id = f.get("objectId", "")
            try:
                source = repos.get_file_content(path=path)
            except Exception as exc:
                self.log.debug("Could not fetch %s: %s", path, exc)
                continue
            if not source:
                continue
            po = parse_page_object(source, file_path=path)
            if po is None or not (po.fields or po.methods):
                skipped_count += 1
                new_state[path] = obj_id  # remember we skipped it
                continue

            doc = _embedding_text(po)
            ids.append(po.fqn)
            documents.append(doc)
            metadatas.append({
                "path": path,
                "package": po.package,
                "class_name": po.class_name,
                "extends": po.extends,
                "field_count": len(po.fields),
                "method_count": len(po.methods),
                # Compact JSON of the full PO, so retrieval can return rich
                # structure without re-fetching the file.
                "payload": json.dumps(po.to_dict()),
            })
            new_state[path] = obj_id
            parsed_count += 1

        if ids:
            self.store.add(
                collection=COLLECTION,
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
        self._save_state(new_state)
        self.log.info(
            "Indexed %d page object(s); skipped %d (no @FindBy/methods); store now has %d POs total",
            parsed_count, skipped_count, self.store.count(COLLECTION),
        )
        return parsed_count

    # ─────────────────────────────────────────────────────────────────────
    # Retrieval
    # ─────────────────────────────────────────────────────────────────────
    def retrieve_relevant(self, *, query_text: str, n_results: int = 3) -> List[PageObject]:
        """Return up to ``n_results`` Page Objects semantically relevant to the query.

        Domain acronyms in the query are expanded inline (RM → "AI Revenue
        Management", MFA → "Multi-Family Asset", etc.) so the embedder gets
        usable semantic signal even for product-specific shorthand.
        """
        if not self.available or not query_text:
            return []
        expanded_query = _expand_acronyms(query_text)
        if expanded_query != query_text:
            self.log.debug("Acronym expansion: %r -> %r", query_text, expanded_query)
        hits = self.store.query(
            collection=COLLECTION,
            query_text=expanded_query,
            n_results=n_results,
        )
        out: List[PageObject] = []
        for hit in hits:
            meta = hit.get("metadata") or {}
            payload = meta.get("payload")
            if not payload:
                continue
            try:
                data = json.loads(payload)
            except Exception:
                continue
            try:
                out.append(PageObject.from_dict(data))
            except Exception:
                continue
        return out

    def retrieve_field_for(self, *, description: str, page_object: PageObject) -> Optional[PageObjectField]:
        """Pick the field in ``page_object`` whose name/selector best fits ``description``.

        Pure name-fuzz; vision/Sonnet handle semantic matches at a higher layer.
        Returns the highest-scoring field, or None if no field is plausible.
        """
        if not (description and page_object.fields):
            return None
        tokens = {t for t in re.findall(r"[a-z0-9]+", description.lower()) if len(t) > 2}
        if not tokens:
            return None
        best: Tuple[int, Optional[PageObjectField]] = (0, None)
        for fld in page_object.fields:
            field_tokens = set(re.findall(r"[a-z0-9]+", fld.name.lower()))
            selector_tokens = set(re.findall(r"[a-z0-9]+", fld.selector.lower()))
            overlap = len(tokens & (field_tokens | selector_tokens))
            if overlap > best[0]:
                best = (overlap, fld)
        return best[1]

    # ─────────────────────────────────────────────────────────────────────
    # State persistence
    # ─────────────────────────────────────────────────────────────────────
    def _load_state(self) -> Dict[str, str]:
        if not self._state_path.exists():
            return {}
        try:
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_state(self, state: Dict[str, str]) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log.warning("Could not persist PO index state: %s", exc)


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
_CAMEL_SPLIT_RE = re.compile(r"(?<!^)(?=[A-Z][a-z])|(?<=[a-z])(?=[A-Z])")


def _split_camel(s: str) -> str:
    """Split CamelCase / PascalCase / acronymInWord names into space-separated tokens.

    ModulesNavPage  -> "RM Left Nav Page"
    MFAResidentDash  -> "MFA Resident Dash"
    """
    if not s:
        return s
    return _CAMEL_SPLIT_RE.sub(" ", s)


def _embedding_text(po: PageObject) -> str:
    """Build the text representation we embed for this Page Object.

    Mixes semantic signals so the embedder gets ALL the context it needs:
      - class name (CamelCase-split for token visibility)
      - package path (where acronyms like ``rm``/``bi`` are
        their own tokens, ready for acronym expansion)
      - acronym expansions (RM → "Revenue Management", etc.)
      - class-level JavaDoc
      - field names (CamelCase-split)
      - visible labels lifted from @FindBy selectors
      - public method names (CamelCase-split)

    The richer the embedding text, the better the retrieval — especially
    for product-domain queries that mix acronyms and full names.
    """
    parts: List[str] = []
    parts.append(_split_camel(po.class_name))
    if po.package:
        parts.append(po.package.replace(".", " "))
    if po.javadoc:
        parts.append(po.javadoc[:300])
    if po.fields:
        field_names = ", ".join(_split_camel(f.name) for f in po.fields[:30])
        parts.append("Fields: " + field_names)
        # Pull visible-label tokens from selectors so a query like
        # "Revenue Management" lands on the right PO even when the field
        # name is just ``rmTile``.
        label_tokens: List[str] = []
        for f in po.fields:
            for tok in re.findall(r"[A-Za-z][\w\- ]{2,}", f.selector):
                if not tok or tok.lower() in {"div", "span", "btn", "true", "false"}:
                    continue
                label_tokens.append(tok)
        if label_tokens:
            parts.append("Selector labels: " + ", ".join(label_tokens[:40]))
    if po.methods:
        parts.append("Methods: " + ", ".join(_split_camel(m.name) for m in po.methods[:30]))
    # Apply acronym expansion last so it sees ALL the tokens we've built up.
    raw = " | ".join(p for p in parts if p)
    return _expand_acronyms(raw)
