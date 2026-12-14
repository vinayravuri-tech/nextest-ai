"""DBAgent — execute team-canonical SQL during APEX runs.

Why this exists
---------------
Many automation tests are DB-validation flows: "click X in the UI,
then verify the audit row in postgres". The navigator drives the UI half;
the DB half historically lived in Java helpers (``DBUtil.getRows(...)``)
that APEX could not reach. Without a DB executor, APEX:

  * cannot reproduce a DB-validation step end-to-end
  * cannot ground its generated Java against real query results
  * is forced to either skip the verification or invent a fake outcome

DBAgent closes that gap. It loads the team's own ``DBConfig`` (so we hit
the same hosts/credentials Java tests would), executes SQL through the
correct driver, and returns a serialisable ``DBQueryResult``.

Safety properties (enforced at construction + per call)
--------------------------------------------------------
  1. **Read-only by default.** Anything other than a leading ``SELECT`` /
     ``WITH ... SELECT`` is refused unless ``APEX_DB_ALLOW_WRITES=true``
     AND the caller passed ``allow_write=True``. Both gates must be open.
  2. **Production URL refusal.** If the resolved JDBC URL host contains
     ``prod`` (without ``preprod``/``non-prod``), the connection is refused.
     The team's automation typically targets sat/qa/dev DBs only; tripping
     this guard means a misconfigured run, not a feature gap.
  3. **Statement cap.** A single ``execute`` runs ONE statement. Multi-
     statement payloads (``;``-joined) are refused — they're the easiest
     way to smuggle a write past the read-only check.
  4. **Bounded results.** Default ``max_rows=200``; explicit override
     required to fetch more. Prevents runaway memory on a 10M-row table.
  5. **Audit trail.** Every executed statement (with parameters, row
     count, duration, verdict) is appended to
     ``apex/output/db-audit/{session}.jsonl`` for forensic review.
  6. **Lazy driver imports.** psycopg2 / pymssql are imported only when an
     actual connection is needed. APEX still runs (with DB disabled) on
     boxes that don't have a DB driver installed.

What we deliberately do NOT do
------------------------------
  * No connection pooling. APEX runs are short; opening one connection
    per query is fine and keeps lifecycle reasoning trivial.
  * No transactions. We're read-only; every execute uses autocommit.
  * No ORM. The team's helpers use ``JdbcTemplate.queryForList`` —
     a list of dicts is the natural Python equivalent.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from apex.codegen.db_config import ConnectionInfo, DBConfig
from apex.config import get_config
from apex.utils.file_utils import write_json
from apex.utils.logger import get_logger


# A query is only "read-only" if its first non-comment, non-whitespace
# keyword is one of these. ``WITH`` is allowed because Postgres CTEs that
# end in SELECT are common in the team's queries XML.
_READ_ONLY_LEADERS = {"SELECT", "WITH", "SHOW", "EXPLAIN"}

# Statements we refuse outright even with allow_write=True. Production-grade
# data manipulation should NOT go through APEX, period.
_BANNED_VERBS = {
    "DROP", "TRUNCATE", "ALTER", "GRANT", "REVOKE", "CREATE", "RENAME", "SHUTDOWN",
}

_COMMENT_LINE_RE = re.compile(r"--[^\n]*")
_COMMENT_BLOCK_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


class DBRefused(RuntimeError):
    """A safety check blocked the operation. Message explains which."""


@dataclass
class DBQueryResult:
    """Serialisable result of a single SQL execution."""

    template: str                       # JdbcTemplate bean id used
    engine: str                         # postgres | mssql | oracle | mysql
    sql: str                            # the EXACT SQL we executed
    parameters: Dict[str, Any] = field(default_factory=dict)
    rows: List[Dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    duration_ms: int = 0
    passed: bool = True
    error: str = ""
    truncated: bool = False             # did we hit max_rows?
    audit_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "template": self.template,
            "engine": self.engine,
            "sql": self.sql,
            "parameters": dict(self.parameters),
            "rows": list(self.rows),
            "row_count": self.row_count,
            "duration_ms": self.duration_ms,
            "passed": self.passed,
            "error": self.error,
            "truncated": self.truncated,
            "audit_path": self.audit_path,
        }


class DBAgent:
    """Multi-engine SQL executor with safety guards + audit log.

    Construct once per APEX run; reuse across steps. Lazy driver imports
    happen on the first ``execute()`` call against a given engine.
    """

    DEFAULT_MAX_ROWS = 200
    AUDIT_SUBDIR = "db-audit"

    def __init__(
        self,
        *,
        db_config: Optional[DBConfig] = None,
        session_id: str = "default",
    ):
        self.cfg = get_config()
        self.log = get_logger("DB")
        self.session_id = session_id
        self._allow_writes_env = os.getenv("APEX_DB_ALLOW_WRITES", "").lower() in {
            "1", "true", "yes",
        }

        try:
            self.db_config = db_config or DBConfig.discover()
        except Exception as exc:
            self.log.warning("DBAgent disabled — could not load DBConfig: %s", exc)
            self.db_config = None  # type: ignore[assignment]

        audit_root = Path(self.cfg.reports_dir).parent / self.AUDIT_SUBDIR
        audit_root.mkdir(parents=True, exist_ok=True)
        self._audit_path = audit_root / f"{self.session_id}.jsonl"

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        """True iff DBConfig loaded and at least one connection was found."""
        return bool(self.db_config and self.db_config.connections)

    def list_templates(self) -> List[str]:
        if not self.db_config:
            return []
        return sorted(self.db_config.connections.keys())

    def list_queries(self) -> List[str]:
        if not self.db_config:
            return []
        return sorted(self.db_config.queries.keys())

    def execute_named(
        self,
        *,
        template: str,
        query_name: str,
        parameters: Optional[Dict[str, Any]] = None,
        max_rows: int = DEFAULT_MAX_ROWS,
        allow_write: bool = False,
    ) -> DBQueryResult:
        """Look up a named query from queries XML and execute it.

        This is the natural counterpart to ``DBUtil.getNamedQuery("X")`` in
        the team's Java tests — APEX-generated code can call this and
        produce results identical to what the Java path would compute.
        """
        if not self.db_config:
            return self._failed_result(
                template=template, sql="", parameters=parameters or {},
                error="DBAgent unavailable (DBConfig not loaded)",
            )
        sql = self.db_config.get_query(query_name)
        if sql is None:
            return self._failed_result(
                template=template, sql="", parameters=parameters or {},
                error=f"named query not found: {query_name!r}",
            )
        return self.execute(
            template=template,
            sql=sql,
            parameters=parameters,
            max_rows=max_rows,
            allow_write=allow_write,
            query_name=query_name,
        )

    def execute(
        self,
        *,
        template: str,
        sql: str,
        parameters: Optional[Dict[str, Any]] = None,
        max_rows: int = DEFAULT_MAX_ROWS,
        allow_write: bool = False,
        query_name: str = "",
    ) -> DBQueryResult:
        """Execute a SQL statement against the named JdbcTemplate.

        ``parameters`` uses ``:name`` placeholders (same as Spring's
        ``NamedParameterJdbcTemplate``); we rewrite to engine-specific
        positional placeholders before passing to the driver.
        """
        params = dict(parameters or {})
        result = DBQueryResult(
            template=template,
            engine="unknown",
            sql=sql,
            parameters=params,
        )

        if not self.db_config:
            return self._fail(result, "DBAgent unavailable (DBConfig not loaded)")

        conn_info = self.db_config.get_connection(template)
        if conn_info is None:
            available = ", ".join(self.list_templates()[:8])
            return self._fail(
                result,
                f"unknown JdbcTemplate {template!r} (available: {available}{'...' if len(self.list_templates()) > 8 else ''})",
            )
        result.engine = conn_info.engine

        # ── Safety gates ───────────────────────────────────────────────
        try:
            self._enforce_safety(conn_info=conn_info, sql=sql, allow_write=allow_write)
        except DBRefused as exc:
            return self._fail(result, str(exc))

        max_rows = max(1, min(int(max_rows), 10_000))

        # ── Run ────────────────────────────────────────────────────────
        started = time.monotonic()
        try:
            self._run(
                conn_info=conn_info,
                sql=sql,
                parameters=params,
                max_rows=max_rows,
                into=result,
            )
        except DBRefused as exc:
            self._fail(result, str(exc))
        except ImportError as exc:
            self._fail(result, f"driver not installed for engine={conn_info.engine}: {exc}")
        except Exception as exc:  # noqa: BLE001 — driver-level errors are diverse
            self._fail(result, f"{exc.__class__.__name__}: {exc}")

        result.duration_ms = int((time.monotonic() - started) * 1000)

        # ── Audit trail ────────────────────────────────────────────────
        self._audit(result, conn_info=conn_info, query_name=query_name)
        result.audit_path = str(self._audit_path)

        status = "PASS" if result.passed else "FAIL"
        self.log.info(
            "DB %s template=%s engine=%s rows=%d duration=%dms%s",
            status, template, conn_info.engine, result.row_count,
            result.duration_ms,
            f" name={query_name}" if query_name else "",
        )
        return result

    # ─────────────────────────────────────────────────────────────────────
    # Safety
    # ─────────────────────────────────────────────────────────────────────
    def _enforce_safety(
        self,
        *,
        conn_info: ConnectionInfo,
        sql: str,
        allow_write: bool,
    ) -> None:
        if not sql or not sql.strip():
            raise DBRefused("empty SQL")

        # Refuse multi-statement payloads. Strip strings/comments first so
        # a semicolon inside a string literal doesn't trip the check.
        stripped = _strip_comments_and_strings(sql)
        if ";" in stripped.strip().rstrip(";"):
            raise DBRefused("multi-statement SQL not allowed — submit one statement at a time")

        leader, verb_set = _classify_statement(stripped)
        if verb_set & _BANNED_VERBS:
            raise DBRefused(f"banned verb in SQL: {sorted(verb_set & _BANNED_VERBS)}")

        is_read_only = leader in _READ_ONLY_LEADERS
        if not is_read_only:
            if not (self._allow_writes_env and allow_write):
                raise DBRefused(
                    f"write SQL refused (leader={leader!r}); set APEX_DB_ALLOW_WRITES=true "
                    "AND pass allow_write=True to override"
                )

        # Production URL guard.
        if _looks_like_prod(conn_info.url):
            raise DBRefused(
                f"refusing to connect: URL appears to target production ({_redact_url(conn_info.url)})"
            )

    # ─────────────────────────────────────────────────────────────────────
    # Driver dispatch
    # ─────────────────────────────────────────────────────────────────────
    def _run(
        self,
        *,
        conn_info: ConnectionInfo,
        sql: str,
        parameters: Dict[str, Any],
        max_rows: int,
        into: DBQueryResult,
    ) -> None:
        if conn_info.engine == "postgres":
            self._run_postgres(conn_info=conn_info, sql=sql, parameters=parameters,
                               max_rows=max_rows, into=into)
        elif conn_info.engine == "mssql":
            self._run_mssql(conn_info=conn_info, sql=sql, parameters=parameters,
                            max_rows=max_rows, into=into)
        elif conn_info.engine == "oracle":
            self._run_oracle(conn_info=conn_info, sql=sql, parameters=parameters,
                             max_rows=max_rows, into=into)
        elif conn_info.engine == "mysql":
            self._run_mysql(conn_info=conn_info, sql=sql, parameters=parameters,
                            max_rows=max_rows, into=into)
        else:
            raise DBRefused(f"unsupported engine: {conn_info.engine!r} (url={_redact_url(conn_info.url)})")

    def _run_postgres(self, **kw) -> None:
        try:
            import psycopg2
            import psycopg2.extras
        except ImportError as exc:  # noqa: F841 — re-raised by caller
            raise
        conn_info: ConnectionInfo = kw["conn_info"]
        sql: str = kw["sql"]
        parameters: Dict[str, Any] = kw["parameters"]
        max_rows: int = kw["max_rows"]
        into: DBQueryResult = kw["into"]

        dsn = _jdbc_to_postgres_dsn(conn_info.url)
        rewritten, ordered = _rewrite_named_params(sql, parameters, style="pyformat")
        with psycopg2.connect(dsn, user=conn_info.username, password=conn_info.password,
                              connect_timeout=10) as conn:
            conn.autocommit = True
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(rewritten, ordered or None)
                _consume_cursor(cur, into=into, max_rows=max_rows)

    def _run_mssql(self, **kw) -> None:
        try:
            import pymssql  # type: ignore[import-not-found]
        except ImportError:
            raise
        conn_info: ConnectionInfo = kw["conn_info"]
        sql: str = kw["sql"]
        parameters: Dict[str, Any] = kw["parameters"]
        max_rows: int = kw["max_rows"]
        into: DBQueryResult = kw["into"]

        server, port, database = _jdbc_to_mssql_parts(conn_info.url)
        rewritten, ordered = _rewrite_named_params(sql, parameters, style="format")
        with pymssql.connect(
            server=server, port=str(port) if port else None, database=database,
            user=conn_info.username, password=conn_info.password,
            login_timeout=10, as_dict=True, autocommit=True,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(rewritten, tuple(ordered) if ordered else None)
                _consume_cursor(cur, into=into, max_rows=max_rows, dict_rows=True)

    def _run_oracle(self, **kw) -> None:
        try:
            import oracledb  # type: ignore[import-not-found]
        except ImportError:
            raise
        conn_info: ConnectionInfo = kw["conn_info"]
        sql: str = kw["sql"]
        parameters: Dict[str, Any] = kw["parameters"]
        max_rows: int = kw["max_rows"]
        into: DBQueryResult = kw["into"]

        dsn = _jdbc_to_oracle_dsn(conn_info.url)
        # oracledb supports named binds natively (``:name``) — pass dict as-is.
        with oracledb.connect(user=conn_info.username, password=conn_info.password,
                              dsn=dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, parameters or {})
                cols = [d[0] for d in (cur.description or [])]
                _consume_cursor(cur, into=into, max_rows=max_rows,
                                column_names=cols)

    def _run_mysql(self, **kw) -> None:
        try:
            import pymysql  # type: ignore[import-not-found]
        except ImportError:
            raise
        conn_info: ConnectionInfo = kw["conn_info"]
        sql: str = kw["sql"]
        parameters: Dict[str, Any] = kw["parameters"]
        max_rows: int = kw["max_rows"]
        into: DBQueryResult = kw["into"]

        host, port, database = _jdbc_to_mysql_parts(conn_info.url)
        rewritten, ordered = _rewrite_named_params(sql, parameters, style="pyformat")
        conn = pymysql.connect(
            host=host, port=port or 3306, database=database,
            user=conn_info.username, password=conn_info.password,
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10, autocommit=True,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(rewritten, ordered or None)
                _consume_cursor(cur, into=into, max_rows=max_rows, dict_rows=True)
        finally:
            conn.close()

    # ─────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────
    def _fail(self, result: DBQueryResult, message: str) -> DBQueryResult:
        result.passed = False
        result.error = message
        self.log.warning("DB refused/failed: %s", message)
        return result

    def _failed_result(
        self, *, template: str, sql: str, parameters: Dict[str, Any], error: str
    ) -> DBQueryResult:
        return DBQueryResult(
            template=template,
            engine="unknown",
            sql=sql,
            parameters=dict(parameters),
            passed=False,
            error=error,
        )

    def _audit(self, result: DBQueryResult, *, conn_info: ConnectionInfo, query_name: str) -> None:
        try:
            entry = {
                "ts": time.time(),
                "session": self.session_id,
                "template": result.template,
                "data_source_bean": conn_info.data_source_bean,
                "engine": conn_info.engine,
                "url": _redact_url(conn_info.url),
                "query_name": query_name,
                "sql": result.sql,
                "parameters": _safe_jsonable(result.parameters),
                "row_count": result.row_count,
                "duration_ms": result.duration_ms,
                "passed": result.passed,
                "truncated": result.truncated,
                "error": result.error,
            }
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, default=str) + "\n")
        except Exception as exc:
            # Audit failures must never break a run.
            self.log.debug("audit write failed: %s", exc)


# ────────────────────────────────────────────────────────────────────────
# Free helpers (no agent state)
# ────────────────────────────────────────────────────────────────────────
_NAMED_PARAM_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)\b")


def _rewrite_named_params(
    sql: str, params: Dict[str, Any], *, style: str
) -> Tuple[str, List[Any]]:
    """Convert ``:name`` placeholders → driver-native style.

    ``pyformat`` → ``%(name)s`` (psycopg2, pymysql). Caller passes the dict.
    ``format``   → ``%s`` positional (pymssql). Caller passes a tuple.

    Unknown names pass through unchanged (the driver will error with the
    real DB context, which is more useful than us second-guessing).
    """
    if not params:
        return sql, []

    if style == "pyformat":
        def sub(m: re.Match) -> str:
            name = m.group(1)
            if name in params:
                return f"%({name})s"
            return m.group(0)
        return _NAMED_PARAM_RE.sub(sub, sql), []

    if style == "format":
        order: List[Any] = []

        def sub(m: re.Match) -> str:
            name = m.group(1)
            if name in params:
                order.append(params[name])
                return "%s"
            return m.group(0)
        return _NAMED_PARAM_RE.sub(sub, sql), order

    raise ValueError(f"unknown param style: {style!r}")


def _consume_cursor(
    cur: Any,
    *,
    into: DBQueryResult,
    max_rows: int,
    dict_rows: bool = False,
    column_names: Optional[List[str]] = None,
) -> None:
    """Pull rows from a DB cursor into ``into.rows`` with truncation."""
    # SELECT-less statements (none here today, but defensive) have no description.
    if cur.description is None:
        into.row_count = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        return

    fetched = cur.fetchmany(max_rows + 1)
    rows: List[Dict[str, Any]] = []
    cols = column_names or [d[0] for d in cur.description]
    for row in fetched[:max_rows]:
        if dict_rows or isinstance(row, dict):
            rows.append(_jsonable_row(row))
        else:
            rows.append(_jsonable_row(dict(zip(cols, row))))
    into.rows = rows
    into.row_count = len(rows)
    if len(fetched) > max_rows:
        into.truncated = True


def _jsonable_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Convert non-JSON types (Decimal, datetime, bytes) to plain strings."""
    out: Dict[str, Any] = {}
    for key, value in row.items():
        out[key] = _jsonable_value(value)
    return out


def _jsonable_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8", errors="replace")
        except Exception:
            return repr(value)
    # Decimal, datetime, UUID, etc. all have str(); good enough for audit + analyser.
    return str(value)


def _safe_jsonable(d: Dict[str, Any]) -> Dict[str, Any]:
    return {k: _jsonable_value(v) for k, v in d.items()}


def _strip_comments_and_strings(sql: str) -> str:
    """Remove SQL comments + quoted string literals (for safety classification only)."""
    no_block = _COMMENT_BLOCK_RE.sub(" ", sql)
    no_line = _COMMENT_LINE_RE.sub(" ", no_block)
    # Drop single-quoted string literals (handles doubled '' inside).
    out: List[str] = []
    i = 0
    in_str = False
    while i < len(no_line):
        ch = no_line[i]
        if in_str:
            if ch == "'":
                # Look ahead for doubled '' — escaped quote, stay in string.
                if i + 1 < len(no_line) and no_line[i + 1] == "'":
                    i += 2
                    continue
                in_str = False
            i += 1
            continue
        if ch == "'":
            in_str = True
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _classify_statement(stripped_sql: str) -> Tuple[str, set]:
    """Return (leading_verb, set_of_all_verbs_seen)."""
    tokens = re.findall(r"[A-Za-z]+", stripped_sql)
    upper = [t.upper() for t in tokens]
    leader = upper[0] if upper else ""
    return leader, set(upper)


def _looks_like_prod(url: str) -> bool:
    lower = (url or "").lower()
    if not lower:
        return False
    if "preprod" in lower or "non-prod" in lower or "nonprod" in lower:
        return False
    return "prod" in lower


def _redact_url(url: str) -> str:
    """Redact credentials embedded in a JDBC URL (rare, but defensive)."""
    if not url:
        return ""
    return re.sub(r"(://)([^@/]+)@", r"\1***@", url)


# ── JDBC URL parsers ────────────────────────────────────────────────────
# We don't try to be exhaustive — just cover the URL shapes the team uses.

def _jdbc_to_postgres_dsn(url: str) -> str:
    """``jdbc:postgresql://host:port/db?opts`` → DSN keyword string."""
    if not url.lower().startswith("jdbc:postgresql:"):
        raise DBRefused(f"not a postgres JDBC URL: {_redact_url(url)}")
    without_prefix = url[len("jdbc:postgresql:"):]
    parsed = urlparse("http:" + without_prefix if not without_prefix.startswith("//") else "http:" + without_prefix)
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    database = (parsed.path or "/").lstrip("/").split("?", 1)[0]
    if not database:
        raise DBRefused(f"postgres URL missing database: {_redact_url(url)}")
    return f"host={host} port={port} dbname={database} application_name=apex"


def _jdbc_to_mssql_parts(url: str) -> Tuple[str, Optional[int], str]:
    """``jdbc:sqlserver://host:port;databaseName=X`` → (host, port, db)."""
    if not url.lower().startswith("jdbc:sqlserver:"):
        raise DBRefused(f"not an mssql JDBC URL: {_redact_url(url)}")
    rest = url[len("jdbc:sqlserver://"):]
    # Properties are ``;``-separated AFTER the authority.
    authority, _, props = rest.partition(";")
    host, _, port_s = authority.partition(":")
    port = int(port_s) if port_s.isdigit() else None
    database = ""
    for pair in props.split(";"):
        if "=" in pair:
            k, _, v = pair.partition("=")
            if k.strip().lower() in {"databasename", "database"}:
                database = v.strip()
                break
    if not database:
        raise DBRefused(f"mssql URL missing databaseName: {_redact_url(url)}")
    return host, port, database


def _jdbc_to_oracle_dsn(url: str) -> str:
    """``jdbc:oracle:thin:@host:port:SID`` or ``...:@//host:port/SERVICE``."""
    if not url.lower().startswith("jdbc:oracle:"):
        raise DBRefused(f"not an oracle JDBC URL: {_redact_url(url)}")
    # Strip "jdbc:oracle:<driver>:@" prefix.
    _, _, rest = url.partition("@")
    return rest


def _jdbc_to_mysql_parts(url: str) -> Tuple[str, Optional[int], str]:
    """``jdbc:mysql://host:port/db?opts`` → (host, port, db)."""
    if not url.lower().startswith("jdbc:mysql:"):
        raise DBRefused(f"not a mysql JDBC URL: {_redact_url(url)}")
    without_prefix = url[len("jdbc:mysql:"):]
    parsed = urlparse("http:" + without_prefix if not without_prefix.startswith("//") else "http:" + without_prefix)
    host = parsed.hostname or "localhost"
    port = parsed.port
    database = (parsed.path or "/").lstrip("/").split("?", 1)[0]
    return host, port, database
