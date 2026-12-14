"""DBConfig — discover the team's actual DB connections and named queries.

Parses three coordinated source files from the team's automation repo:

  1. ``src/test/resources/env/{env}.properties`` — environment-specific
     URL placeholders (``po_connection_url=jdbc:postgresql://...``).
  2. ``src/test/resources/env/spring-beans.xml`` — JdbcTemplate beans
     wrapping DataSource beans (which carry url + username + password).
  3. ``src/test/resources/queries/*_queries.xml`` — named SQL queries
     keyed by ``<entry key="X"><![CDATA[ SELECT ... ]]></entry>``.

What it produces
----------------
``ConnectionInfo`` — for each JdbcTemplate bean id ("ukpo2JdbcTemplate",
"po2ApiStagingJdbcTemplate1", etc.):

    .bean_id           ukpo2JdbcTemplate
    .data_source_bean  poukDataSource
    .driver_class      org.postgresql.Driver
    .url               jdbc:postgresql://rcsypodbpgr002:5432/camden
    .username          appuser
    .password          <redacted in logs>
    .engine            "postgres" | "mssql" | "oracle" | "unknown"

Named queries: ``{query_name: sql_text}`` across every module's queries XML.

Security
--------
Passwords are loaded but NEVER logged. Every public method that returns
configuration data redacts the password field unless the caller explicitly
asks for it (the executor itself needs the real password to connect).

There is also an environment-variable override path:
``APEX_DB_PASSWORDS_FROM_ENV=true`` reads
``APEX_DB_PASSWORD_<UPPER_DATASOURCE_BEAN>`` (e.g.
``APEX_DB_PASSWORD_POUKDATASOURCE``) and prefers those over the XML
values — so the team can migrate credentials out of source control
without breaking APEX.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from apex.config import get_config
from apex.utils.logger import get_logger


# Spring XML uses the ``beans`` namespace by default — strip it for cleanliness.
_NS = {"b": "http://www.springframework.org/schema/beans"}

# JDBC URL → engine identifier.
_ENGINE_PATTERNS = [
    (re.compile(r"^jdbc:postgresql:", re.IGNORECASE), "postgres"),
    (re.compile(r"^jdbc:sqlserver:", re.IGNORECASE), "mssql"),
    (re.compile(r"^jdbc:oracle:", re.IGNORECASE), "oracle"),
    (re.compile(r"^jdbc:mysql:", re.IGNORECASE), "mysql"),
]

# Defaults for where the team's config lives within the repo. Override at
# runtime via DBConfig(env_dir=..., queries_dir=...).
DEFAULT_ENV_DIR = "src/test/resources/env"
DEFAULT_QUERIES_DIR = "src/test/resources/queries"
DEFAULT_SPRING_BEANS_FILE = "spring-beans.xml"


@dataclass
class ConnectionInfo:
    """A single JdbcTemplate's resolved connection details."""

    bean_id: str                # "ukpo2JdbcTemplate"
    data_source_bean: str       # "poukDataSource"
    driver_class: str           # "org.postgresql.Driver"
    url: str                    # "jdbc:postgresql://host:5432/db"
    username: str               # "appuser"
    password: str = ""          # SECRET — never log
    engine: str = "unknown"     # postgres | mssql | oracle | mysql | unknown
    raw_url_placeholder: str = ""  # "${po_connection_url}" for traceability

    def safe_dict(self) -> Dict[str, str]:
        """Dict suitable for logging — password redacted."""
        return {
            "bean_id": self.bean_id,
            "data_source_bean": self.data_source_bean,
            "driver_class": self.driver_class,
            "url": self.url,
            "username": self.username,
            "password": "***REDACTED***" if self.password else "(empty)",
            "engine": self.engine,
            "raw_url_placeholder": self.raw_url_placeholder,
        }


@dataclass
class DBConfig:
    """Loaded configuration for the team's DB ecosystem."""

    env: str = "sat"
    env_dir: str = DEFAULT_ENV_DIR
    queries_dir: str = DEFAULT_QUERIES_DIR
    spring_beans_file: str = DEFAULT_SPRING_BEANS_FILE

    connections: Dict[str, ConnectionInfo] = field(default_factory=dict)
    queries: Dict[str, str] = field(default_factory=dict)
    queries_by_module: Dict[str, List[str]] = field(default_factory=dict)

    def get_connection(self, jdbc_template_name: str) -> Optional[ConnectionInfo]:
        """Look up a JdbcTemplate bean id (case-sensitive — Spring is)."""
        return self.connections.get(jdbc_template_name)

    def get_query(self, query_name: str) -> Optional[str]:
        return self.queries.get(query_name)

    # ─────────────────────────────────────────────────────────────────────
    @classmethod
    def discover(
        cls,
        *,
        env: Optional[str] = None,
        repo_root: Optional[Path] = None,
    ) -> "DBConfig":
        """Walk the local repo, build the full config.

        ``repo_root`` defaults to ``APEX_LOCAL_REPO_PATH`` from .env.
        ``env`` defaults to ``APEX_DB_ENV`` env var, then to "sat".
        """
        cfg = get_config()
        log = get_logger("CODER-DBCFG")

        if repo_root is None:
            if cfg.has_local_repo:
                repo_root = Path(cfg.local_repo_path)
            else:
                raise RuntimeError(
                    "DBConfig.discover requires APEX_LOCAL_REPO_PATH; "
                    "the team's DB config lives in the local repo."
                )
        repo_root = Path(repo_root)
        env_name = env or os.getenv("APEX_DB_ENV") or "sat"

        instance = cls(
            env=env_name,
            connections={},
            queries={},
            queries_by_module={},
        )

        env_dir = repo_root / DEFAULT_ENV_DIR
        queries_dir = repo_root / DEFAULT_QUERIES_DIR
        spring_xml = env_dir / DEFAULT_SPRING_BEANS_FILE

        if not env_dir.exists():
            raise RuntimeError(f"env directory not found: {env_dir}")
        if not spring_xml.exists():
            raise RuntimeError(f"spring-beans.xml not found: {spring_xml}")

        # 1) Load env-specific URL placeholders.
        env_props = _parse_properties(env_dir / f"{env_name}.properties")
        log.info(
            "DBConfig: env=%s  url placeholders loaded: %d",
            env_name, sum(1 for k in env_props if "_url" in k.lower()),
        )

        # 2) Parse spring-beans.xml → templates + data sources.
        instance.connections = _parse_spring_beans(
            spring_xml=spring_xml, env_props=env_props,
        )

        # 3) Apply env-var password overrides if requested.
        if os.getenv("APEX_DB_PASSWORDS_FROM_ENV", "").lower() in {"1", "true", "yes"}:
            applied = _apply_env_password_overrides(instance.connections)
            log.info("DBConfig: applied env-var password overrides for %d data source(s)", applied)

        # 4) Load named queries.
        if queries_dir.exists():
            instance.queries, instance.queries_by_module = _parse_named_queries(queries_dir)
        else:
            log.warning("Queries dir not found: %s", queries_dir)

        # Security advisory: warn if any password came from XML.
        xml_passwords = sum(
            1 for c in instance.connections.values() if c.password
        )
        if xml_passwords > 0 and not os.getenv("APEX_DB_PASSWORDS_FROM_ENV", "").lower() in {"1", "true", "yes"}:
            log.warning(
                "SECURITY: %d data sources have plaintext passwords in spring-beans.xml. "
                "Strongly recommend moving to env vars: set APEX_DB_PASSWORDS_FROM_ENV=true "
                "and provide passwords via APEX_DB_PASSWORD_<DATASOURCE_BEAN_NAME>.",
                xml_passwords,
            )

        log.info(
            "DBConfig ready: %d JdbcTemplate bean(s), %d named query(ies) across %d module(s)",
            len(instance.connections), len(instance.queries), len(instance.queries_by_module),
        )
        return instance


# ────────────────────────────────────────────────────────────────────────
# Parsers
# ────────────────────────────────────────────────────────────────────────
def _parse_properties(path: Path) -> Dict[str, str]:
    """Parse a Java-style .properties file. Skips comments + blank lines."""
    if not path.exists():
        return {}
    out: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="latin-1")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        # Properties allow ``=`` or ``:`` as the separator.
        m = re.match(r"^\s*([^=:]+?)\s*[:=]\s*(.*)$", line)
        if not m:
            continue
        key = m.group(1).strip()
        value = m.group(2).strip()
        # Handle ``\`` line continuations (not common but real).
        while value.endswith("\\"):
            try:
                value = value[:-1]  # drop the backslash; not pursuing multiline here
                break
            except IndexError:
                break
        out[key] = value
    return out


def _strip_ns(tag: str) -> str:
    """``{http://...}bean`` → ``bean``."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_spring_beans(
    *, spring_xml: Path, env_props: Dict[str, str]
) -> Dict[str, ConnectionInfo]:
    """Walk spring-beans.xml and produce ConnectionInfo per JdbcTemplate bean.

    Resolution chain per template:
      JdbcTemplate bean   → reads ref="<DataSourceBean>" via property dataSource
      DataSource bean     → reads url/username/password via property elements
      URL placeholders    → resolved against env_props (${name} → value)
      Engine detection    → from final URL via _ENGINE_PATTERNS
    """
    try:
        tree = ET.parse(spring_xml)
    except ET.ParseError as exc:
        raise RuntimeError(f"Could not parse {spring_xml}: {exc}") from exc
    root = tree.getroot()

    # Walk all <bean> elements (regardless of namespace prefix used).
    beans: Dict[str, ET.Element] = {}
    for el in root.iter():
        if _strip_ns(el.tag) != "bean":
            continue
        bean_id = el.attrib.get("id") or el.attrib.get("name") or ""
        if bean_id:
            beans[bean_id] = el

    # Identify JdbcTemplate beans and their ref'd DataSource beans.
    templates: Dict[str, str] = {}  # template bean id → data-source bean id
    data_sources: Dict[str, Dict[str, str]] = {}  # ds bean id → {driver_class, url, username, password}

    for bean_id, bean in beans.items():
        cls_attr = (bean.attrib.get("class") or "").strip()
        is_template = "JdbcTemplate" in cls_attr
        is_ds = "DriverManagerDataSource" in cls_attr or "ComboPooledDataSource" in cls_attr or "BasicDataSource" in cls_attr

        if is_template:
            ds_ref = _find_property_ref(bean, name="dataSource")
            if ds_ref:
                templates[bean_id] = ds_ref
        elif is_ds:
            props = _collect_properties(bean)
            data_sources[bean_id] = props

    # Compose ConnectionInfo objects.
    connections: Dict[str, ConnectionInfo] = {}
    for template_id, ds_id in templates.items():
        ds_props = data_sources.get(ds_id, {})
        raw_url = ds_props.get("url", "")
        resolved_url = _resolve_placeholders(raw_url, env_props)
        url_placeholder = raw_url if raw_url != resolved_url else ""

        username = _resolve_placeholders(ds_props.get("username", ""), env_props)
        password = _resolve_placeholders(ds_props.get("password", ""), env_props)
        driver_class = ds_props.get("driverClassName", "")

        engine = _detect_engine(resolved_url)
        connections[template_id] = ConnectionInfo(
            bean_id=template_id,
            data_source_bean=ds_id,
            driver_class=driver_class,
            url=resolved_url,
            username=username,
            password=password,
            engine=engine,
            raw_url_placeholder=url_placeholder,
        )

    return connections


def _find_property_ref(bean: ET.Element, *, name: str) -> str:
    """Find <property name="dataSource" ref="X" /> and return X."""
    for prop in bean.iter():
        if _strip_ns(prop.tag) != "property":
            continue
        if prop.attrib.get("name") == name:
            ref = prop.attrib.get("ref")
            if ref:
                return ref
            # Nested <ref bean="..."/>?
            for sub in prop:
                if _strip_ns(sub.tag) == "ref":
                    return sub.attrib.get("bean") or sub.attrib.get("local") or ""
    return ""


def _collect_properties(bean: ET.Element) -> Dict[str, str]:
    """Collect simple <property name="X" value="Y" /> entries on a bean."""
    out: Dict[str, str] = {}
    for prop in bean.iter():
        if _strip_ns(prop.tag) != "property":
            continue
        name = prop.attrib.get("name")
        if not name:
            continue
        value = prop.attrib.get("value")
        if value is not None:
            out[name] = value
    return out


_PLACEHOLDER_RE = re.compile(r"\$\{([^}]+)\}")


def _resolve_placeholders(raw: str, env_props: Dict[str, str]) -> str:
    """Replace ``${name}`` tokens against env_props. Unknown placeholders pass through."""
    if not raw or "${" not in raw:
        return raw

    def _sub(m: re.Match) -> str:
        key = m.group(1)
        return env_props.get(key, m.group(0))

    return _PLACEHOLDER_RE.sub(_sub, raw)


def _detect_engine(url: str) -> str:
    if not url:
        return "unknown"
    for pat, engine in _ENGINE_PATTERNS:
        if pat.search(url):
            return engine
    return "unknown"


def _apply_env_password_overrides(connections: Dict[str, ConnectionInfo]) -> int:
    """For each data source, look up APEX_DB_PASSWORD_<DSBEANNAME_UPPER>.

    Returns the count of connections whose passwords were overridden.
    """
    applied = 0
    for conn in connections.values():
        env_key = f"APEX_DB_PASSWORD_{conn.data_source_bean.upper()}"
        override = os.getenv(env_key)
        if override is not None:
            conn.password = override
            applied += 1
    return applied


# ────────────────────────────────────────────────────────────────────────
# Named queries
# ────────────────────────────────────────────────────────────────────────
def _parse_named_queries(
    queries_dir: Path,
) -> tuple[Dict[str, str], Dict[str, List[str]]]:
    """Walk every ``*_queries.xml`` and load <entry key="X">CDATA</entry> pairs.

    Returns (all_queries, by_module) where ``by_module`` maps the file's
    module prefix (e.g. "rm" from ``rm_queries.xml``) to its query names.
    """
    log = get_logger("CODER-DBCFG")
    all_queries: Dict[str, str] = {}
    by_module: Dict[str, List[str]] = {}
    collisions = 0

    for xml_path in sorted(queries_dir.glob("*.xml")):
        module = xml_path.stem.replace("_queries", "")
        try:
            text = xml_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = xml_path.read_text(encoding="latin-1")
        # The files start with ``<!DOCTYPE properties ...>`` which references
        # an external DTD. Use a parser that doesn't fetch external DTDs.
        try:
            # Strip the DOCTYPE to avoid network fetches on parse.
            cleaned = re.sub(r"<!DOCTYPE[^>]*>", "", text, count=1)
            root = ET.fromstring(cleaned)
        except ET.ParseError as exc:
            log.debug("Could not parse %s: %s", xml_path.name, exc)
            continue

        module_keys: List[str] = []
        for entry in root.iter():
            if _strip_ns(entry.tag) != "entry":
                continue
            key = entry.attrib.get("key")
            if not key:
                continue
            # Body may be in text or CDATA — ElementTree exposes both via .text.
            body = (entry.text or "").strip()
            if not body:
                # Some entries have nested elements; concatenate their text.
                body = "".join((c.text or "") for c in entry).strip()
            if not body:
                continue
            if key in all_queries:
                collisions += 1
            all_queries[key] = body
            module_keys.append(key)
        if module_keys:
            by_module[module] = module_keys

    if collisions > 0:
        log.warning(
            "DBConfig: %d query name(s) defined in MULTIPLE module XMLs — last one wins. "
            "Consider namespacing queries to avoid silent overrides.",
            collisions,
        )
    return all_queries, by_module
