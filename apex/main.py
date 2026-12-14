"""APEX command-line entry point.

Usage examples (run from repository root, after installing requirements):

    python -m apex.main run --testcase TC-DEMO
    python -m apex.main run --goal "Verify lease renewal expired payment flow"
    python -m apex.main suite --plan 42 --suite 1234
    python -m apex.main predict --testcase TC-DEMO
    python -m apex.main redteam --testcase TC-DEMO --i-understand
    python -m apex.main schedule
    python -m apex.main schedule --once         # run nightly targets immediately
    python -m apex.main ask "Which test cases failed most this sprint?"
    python -m apex.main voice
"""
from __future__ import annotations

import sys
from pathlib import Path

import click

from apex.config import REPO_ROOT, get_config
from apex.orchestrator.apex_orchestrator import ApexOrchestrator
from apex.utils.logger import configure_logging, get_console, get_logger


def _bootstrap() -> None:
    log_dir = Path(REPO_ROOT) / "output" / "logs"
    configure_logging(log_dir=log_dir)
    get_config()


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
def cli() -> None:
    """APEX — Autonomous Product Experience Agent."""


# ─────────────────────────────────────────────────────────────────────────
# run
# ─────────────────────────────────────────────────────────────────────────
@cli.command("run")
@click.option("--testcase", "tc_id", help="TFS / Azure Test Plans test case id (or fixture name).")
@click.option("--goal", "goal", help="Plain English goal — APEX will synthesise the test case.")
@click.option("--with-adversary/--no-adversary", default=False,
              help="Run AdversaryAgent in parallel. Refused if URL contains 'prod' or interlock is off.")
def cmd_run(tc_id: str | None, goal: str | None, with_adversary: bool) -> None:
    if not tc_id and not goal:
        raise click.UsageError("Provide --testcase TC-ID or --goal '<text>'.")
    if tc_id and goal:
        raise click.UsageError("Use --testcase OR --goal, not both.")

    _bootstrap()
    cfg = get_config()
    if with_adversary and cfg.adversary_target_is_prod():
        get_console().print("[red bold]REFUSED: APEX_PRODUCT_URL appears to be production.[/red bold]")
        sys.exit(3)
    if with_adversary and not cfg.adversary_allowed:
        get_console().print(
            "[yellow]--with-adversary requires APEX_ADVERSARY_ALLOWED=true in .env. Skipping.[/yellow]"
        )
        with_adversary = False

    orchestrator = ApexOrchestrator(adversary_acknowledged=with_adversary)
    if tc_id:
        result = orchestrator.run_test_case(tc_id)
    else:
        result = orchestrator.run_goal(goal)  # type: ignore[arg-type]
    sys.exit(0 if result.goal_achieved else 1)


# ─────────────────────────────────────────────────────────────────────────
# suite
# ─────────────────────────────────────────────────────────────────────────
@cli.command("suite")
@click.option("--plan", "plan_id", type=int, required=True)
@click.option("--suite", "suite_id", type=int, required=True)
def cmd_suite(plan_id: int, suite_id: int) -> None:
    _bootstrap()
    orchestrator = ApexOrchestrator()
    cases = orchestrator.integrator.fetch_suite(plan_id=plan_id, suite_id=suite_id)
    if not cases:
        get_console().print("[yellow]Suite is empty or could not be fetched.[/yellow]")
        sys.exit(2)
    failures = 0
    for tc in cases:
        result = orchestrator.run_test_case(tc.id)
        if not result.goal_achieved:
            failures += 1
    sys.exit(0 if failures == 0 else 1)


# ─────────────────────────────────────────────────────────────────────────
# predict
# ─────────────────────────────────────────────────────────────────────────
@cli.command("predict")
@click.option("--testcase", "tc_id", help="Single test case id.")
@click.option("--suite-name", "suite_name", help="(Reserved) suite-name based prediction.")
def cmd_predict(tc_id: str | None, suite_name: str | None) -> None:
    if not tc_id and not suite_name:
        raise click.UsageError("Provide --testcase or --suite-name.")
    _bootstrap()
    orchestrator = ApexOrchestrator()
    if tc_id:
        orchestrator.predict_only(tc_id)
    else:
        get_console().print(
            f"[yellow]Suite-name prediction ({suite_name!r}) requires Azure suite resolution. "
            f"Use --testcase TC-ID for now.[/yellow]"
        )


# ─────────────────────────────────────────────────────────────────────────
# redteam
# ─────────────────────────────────────────────────────────────────────────
@cli.command("redteam")
@click.option("--testcase", "tc_id", required=True)
@click.option("--i-understand", "ack", is_flag=True,
              help="Required to run AdversaryAgent. Confirms operator authorisation.")
def cmd_redteam(tc_id: str, ack: bool) -> None:
    _bootstrap()
    cfg = get_config()
    if cfg.adversary_target_is_prod():
        get_console().print(
            "[red bold]REFUSED: APEX_PRODUCT_URL appears to be production. "
            "AdversaryAgent will not run.[/red bold]"
        )
        sys.exit(3)
    if not ack or not cfg.adversary_allowed:
        get_console().print(
            "[yellow]redteam requires --i-understand AND APEX_ADVERSARY_ALLOWED=true.[/yellow]"
        )
        sys.exit(2)
    orchestrator = ApexOrchestrator(adversary_acknowledged=True)
    result = orchestrator.run_test_case(tc_id)
    sys.exit(0 if result.goal_achieved else 1)


# ─────────────────────────────────────────────────────────────────────────
# schedule
# ─────────────────────────────────────────────────────────────────────────
@cli.command("schedule")
@click.option("--once", is_flag=True, help="Run the configured nightly targets once and exit.")
def cmd_schedule(once: bool) -> None:
    _bootstrap()
    from apex.scheduler.nightly_runner import NightlyRunner
    runner = NightlyRunner()
    if once:
        runner.run_once_now()
    else:
        runner.run_forever()


# ─────────────────────────────────────────────────────────────────────────
# ask
# ─────────────────────────────────────────────────────────────────────────
@cli.command("ask")
@click.argument("question", nargs=-1, required=True)
def cmd_ask(question: tuple[str, ...]) -> None:
    text = " ".join(question)
    _bootstrap()
    from apex.agents.memory_agent import MemoryAgent
    agent = MemoryAgent()
    answer = agent.answer_question(text)
    get_console().print(answer)


# ─────────────────────────────────────────────────────────────────────────
# warmup
# ─────────────────────────────────────────────────────────────────────────
@cli.command("warmup")
@click.option("--skip-driver", is_flag=True, help="Skip Chrome driver spin-up.")
@click.option("--skip-embedder", is_flag=True, help="Skip sentence-transformers model load.")
def cmd_warmup(skip_driver: bool, skip_embedder: bool) -> None:
    """Pre-load expensive pieces (embedder model, Chrome driver) so the
    first ``apex run`` after this doesn't pay cold-start latency. Useful
    before kicking off a nightly suite — embedder load is ~10s, driver
    init is ~5s.
    """
    _bootstrap()
    import time as _time

    console = get_console()
    t0 = _time.monotonic()

    if not skip_embedder:
        console.print("[cyan]Warming embedder (sentence-transformers)...[/cyan]")
        from apex.memory.embedding_client import EmbeddingClient
        client = EmbeddingClient()
        if client.available:
            _ = client.embed_one("warmup")  # forces model load
            console.print(f"  [green]ready[/green] ({client.provider}, dim={client.dimension})")
        else:
            console.print("  [yellow]embedder unavailable[/yellow] (no OPENAI key + sentence-transformers not installed)")

    if not skip_driver:
        console.print("[cyan]Warming Chrome driver...[/cyan]")
        from apex.browser.apex_driver import build_driver
        d = build_driver(headless=True)
        try:
            d.get("about:blank")
            console.print("  [green]ready[/green] (driver spun up + smoke-tested)")
        finally:
            try:
                d.quit()
            except Exception:
                pass

    elapsed = _time.monotonic() - t0
    console.print(f"[dim]Warmup done in {elapsed:.1f}s. Next `apex run` will skip cold-start overhead.[/dim]")


# ─────────────────────────────────────────────────────────────────────────
# index
# ─────────────────────────────────────────────────────────────────────────
@cli.command("index")
@click.option("--force", is_flag=True, help="Re-embed every file, ignoring the per-path SHA cache.")
@click.option("--path-prefix", default="/src/test/java",
              help="Repo path prefix to index. Default: /src/test/java")
@click.option("--skip-tests", is_flag=True, help="Skip the test-files RAG index.")
@click.option("--skip-pages", is_flag=True, help="Skip the Page Object index.")
def cmd_index(force: bool, path_prefix: str, skip_tests: bool, skip_pages: bool) -> None:
    """Build the RAG + Page Object indexes used during execution and code-gen."""
    _bootstrap()
    from apex.codegen.repo_index import RepoIndex
    from apex.codegen.pom_index import PageObjectIndex

    cfg = get_config()
    console = get_console()
    total = 0

    if not skip_tests:
        ri = RepoIndex()
        if ri.available:
            console.print("[cyan]Indexing Java test files...[/cyan]")
            n = ri.index_if_stale(path_prefix=path_prefix, force=force)
            console.print(f"  Test files indexed: [green]{n}[/green] new/changed")
            total += n
        else:
            console.print(
                "[yellow]RepoIndex unavailable. Need APEX_LOCAL_REPO_PATH "
                f"(current: {cfg.has_local_repo}) OR AZURE_PAT+AZURE_REPO_NAME "
                f"(current: {cfg.has_azure}), plus chromadb + an embedder.[/yellow]"
            )

    if not skip_pages:
        pi = PageObjectIndex()
        if pi.available:
            console.print("[cyan]Indexing Page Objects (*Page.java)...[/cyan]")
            n = pi.index_if_stale(path_prefix=path_prefix, force=force)
            console.print(f"  Page Objects indexed: [green]{n}[/green] new/changed")
            total += n
        else:
            console.print(
                "[yellow]PageObjectIndex unavailable. Same requirements as RepoIndex.[/yellow]"
            )

    if total == 0 and not (skip_tests and skip_pages):
        console.print("[dim]Everything was already up to date.[/dim]")


# ─────────────────────────────────────────────────────────────────────────
# train  (paired-corpus training)
# ─────────────────────────────────────────────────────────────────────────
@cli.command("train")
@click.option("--force", is_flag=True, help="Rebuild from scratch, ignoring per-file cache.")
@click.option("--max-files", type=int, default=0, help="Limit Java files scanned (for testing).")
@click.option("--path-prefix", default="/src/test/java", help="Repo path prefix.")
@click.option("--skip-style-guide", is_flag=True, help="Don't run the Sonnet style-guide distillation.")
def cmd_train(force: bool, max_files: int, path_prefix: str, skip_style_guide: bool) -> None:
    """Train APEX on the team's actual test repo.

    Walks every ``*Test.java`` / ``*Tests.java`` under the configured local
    or Azure repo, extracts the ``@AzureTestCaseId`` annotation on each test
    method, fetches the linked TFS test cases (read-only), and embeds the
    resulting (test-case-steps, Java-method-body) pairs into Chroma.

    After indexing, distills a structured team style guide via Sonnet that
    captures HOW your team writes tests (class structure, reporting wrapper
    usage, page-factory pattern, assertion idioms, etc.). The style guide
    is merged into the code-gen system prompt on every subsequent ``apex run``.

    Net effect: when APEX generates Java for a new test case, it sees both
    the most-similar (TC, Java) pair from your repo AND the distilled style
    guide. Output reads like the team wrote it.
    """
    _bootstrap()
    from apex.codegen.training_corpus import TrainingCorpus
    from apex.brain.claude_sonnet import ClaudeSonnetClient

    console = get_console()
    cfg = get_config()

    corpus = TrainingCorpus()
    if not corpus.available:
        console.print(
            "[yellow]TrainingCorpus unavailable — needs embedder + chromadb. "
            f"has_openai={cfg.has_openai}  has_local_repo={cfg.has_local_repo}  has_azure={cfg.has_azure}[/yellow]"
        )
        sys.exit(2)

    # ── 1. Build the paired (TC, Java) corpus ──────────────────────────
    console.print("[cyan]Step 1/2 — Building (TC → Java) paired training corpus...[/cyan]")
    summary = corpus.build(force=force, max_files=max_files, path_prefix=path_prefix)
    if summary.get("status") == "skipped":
        console.print(f"[yellow]Build skipped: {summary.get('reason')}[/yellow]")
        sys.exit(2)
    console.print(
        f"  [green]Pairs added:[/green] {summary.get('pairs_added', 0)}  "
        f"(scanned {summary.get('files_scanned', 0)} Java files, "
        f"fetched {summary.get('tcs_fetched', 0)} TCs from TFS, "
        f"skipped {summary.get('tcs_skipped_or_failed', 0)})"
    )
    console.print(f"  [dim]Collection now contains {summary.get('collection_size', 0)} total pairs[/dim]")

    # ── 2. Distill the team style guide ────────────────────────────────
    if skip_style_guide:
        console.print("[dim]Style-guide distillation skipped (--skip-style-guide).[/dim]")
        return
    if summary.get("collection_size", 0) < 3:
        console.print("[yellow]Not enough pairs to distill a useful style guide (need ≥3).[/yellow]")
        return
    console.print("[cyan]Step 2/2 — Distilling team style guide (one Sonnet call, ~$0.05)...[/cyan]")
    sonnet = ClaudeSonnetClient()
    guide = corpus.distill_style(sonnet=sonnet)
    if guide:
        console.print(
            f"  [green]Style guide written:[/green] {corpus.style_guide_path} "
            f"([dim]{len(guide):,} chars[/dim])"
        )
        console.print(
            "  [dim]Will auto-merge into every future code-gen system prompt.[/dim]"
        )
    else:
        console.print("[yellow]Style guide distillation produced no output.[/yellow]")


# ─────────────────────────────────────────────────────────────────────────
# repair  (self-evolving Page Objects)
# ─────────────────────────────────────────────────────────────────────────
@cli.command("repair")
@click.option("--list", "list_only", is_flag=True, help="List available patches without applying.")
@click.option("--apply", "session_id", default=None, help="Apply patches from this session id.")
def cmd_repair(list_only: bool, session_id: str | None) -> None:
    """Review or apply Page Object selector repairs emitted by past runs.

    Every time APEX heals a broken selector AND reverse-matches it to a
    known @FindBy field, a Java patch is written under apex/output/po-patches/.
    Use ``--list`` to see what's available, ``--apply <session>`` to apply
    a specific session's patches to your local repo (operator-reviewed).
    """
    _bootstrap()
    from apex.agents.po_repair_agent import PORepairAgent
    import json as _json
    from pathlib import Path as _Path

    console = get_console()
    agent = PORepairAgent()
    patches_dir = agent.patches_dir

    if not patches_dir.exists() or not any(patches_dir.iterdir()):
        console.print("[yellow]No PO repair patches available yet.[/yellow]")
        console.print("[dim]Patches are emitted by `apex run` when heals reverse-match to known Page Object fields.[/dim]")
        return

    if list_only or session_id is None:
        # Enumerate summaries.
        summaries = sorted(patches_dir.glob("PORepair-*-summary.json"))
        if not summaries:
            console.print("[yellow]No PO repair summaries on disk yet.[/yellow]")
            return
        console.print("[bold]Available PO repair sessions:[/bold]")
        for s in summaries:
            try:
                data = _json.loads(s.read_text(encoding="utf-8"))
            except Exception:
                continue
            session = data.get("session_id", s.stem)
            patches = data.get("patch_files", [])
            eligible = data.get("eligible", [])
            console.print(
                f"  [cyan]{session}[/cyan]  patches: {len(patches)}  "
                f"field repairs: {len(eligible)}  generated: {data.get('generated_at', '?')[:19]}"
            )
            for c in eligible[:5]:
                console.print(
                    f"    [dim]→ {c['po_class_name']}.{c['po_field_name']}: "
                    f"{c['old_strategy']}='{c['old_selector'][:50]}...' "
                    f"→ {c['new_strategy']}='{c['new_selector'][:50]}...' "
                    f"({c['confidence']}%)[/dim]"
                )
        console.print()
        console.print("[bold]Apply a session's patches with:[/bold] [cyan]apex repair --apply <session-id>[/cyan]")
        return

    # --apply path
    if not session_id:
        console.print("[red]--apply requires a session id. See `apex repair --list`.[/red]")
        sys.exit(2)
    try:
        applied = agent.apply_patches(session_id=session_id)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(2)
    except Exception as exc:
        console.print(f"[red]Patch apply errored: {exc}[/red]")
        sys.exit(2)
    if applied:
        console.print(f"[green]Applied {applied} patch(es). Review with `git diff`, then commit.[/green]")
    else:
        console.print("[yellow]No patches applied (already merged, or hunks failed to match).[/yellow]")


# ─────────────────────────────────────────────────────────────────────────
# demo-ready — single GO/NO-GO preflight + cache warmup for the demo
# ─────────────────────────────────────────────────────────────────────────
@cli.command("demo-ready")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON for scripting.")
def cmd_demo_ready(as_json: bool) -> None:
    """Pre-flight + warmup for a live demo.

    Run this 5 minutes before stage. Returns:
      0 = GO (everything green; first run will be instant)
      1 = NO-GO (critical subsystem is red)
      2 = MIXED (warnings only; demo possible)
    """
    _bootstrap()
    import json as _json
    from apex.quality.demo_ready import run as run_demo_ready

    report = run_demo_ready()
    if as_json:
        click.echo(_json.dumps(report.to_dict(), indent=2))
        sys.exit(report.exit_code())

    console = get_console()
    ICON = {"ok": "[green]✓[/green]", "warn": "[yellow]![/yellow]", "fail": "[red]✗[/red]"}
    console.print()
    console.print("[bold]APEX // DEMO-READY PREFLIGHT[/bold]")
    console.print()
    for c in report.checks:
        icon = ICON.get(c.status, "?")
        console.print(f"  {icon}  {c.name:30}  {c.summary}  [dim]({c.duration_ms}ms)[/dim]")
    console.print()
    if report.go and not report.warnings:
        console.print(f"[bold green]GO[/bold green] — all checks green in {report.total_duration_ms}ms.")
        console.print("First run on stage will be instant.")
    elif report.go:
        console.print(
            f"[bold yellow]GO with caveats[/bold yellow] — {len(report.warnings)} warning(s). "
            "Demo possible but inspect the items above."
        )
    else:
        console.print(
            f"[bold red]NO-GO[/bold red] — {len(report.critical_fails)} critical failure(s). "
            "Do NOT start the demo until these are fixed."
        )
        for c in report.critical_fails:
            console.print(f"     [red]{c.name}[/red]: {c.summary}")
    sys.exit(report.exit_code())


# ─────────────────────────────────────────────────────────────────────────
# doctor — full subsystem health check
# ─────────────────────────────────────────────────────────────────────────
@cli.command("doctor")
@click.option("--json", "as_json", is_flag=True, help="Emit the report as JSON for programmatic use.")
def cmd_doctor(as_json: bool) -> None:
    """Probe every APEX subsystem and report what works.

    Exits with 0 (all healthy), 1 (critical failure), or 2 (non-critical failure).
    """
    _bootstrap()
    from apex.quality.doctor import (
        STATUS_FAIL, STATUS_OK, STATUS_SKIP, STATUS_WARN, run_all,
    )
    import json as _json

    report = run_all()
    if as_json:
        click.echo(_json.dumps(report.to_dict(), indent=2))
        sys.exit(report.exit_code())

    console = get_console()
    colour = {
        STATUS_OK: "green",
        STATUS_WARN: "yellow",
        STATUS_FAIL: "red",
        STATUS_SKIP: "dim",
    }
    icon = {STATUS_OK: "✓", STATUS_WARN: "!", STATUS_FAIL: "✗", STATUS_SKIP: "-"}
    last_cat = ""
    for p in report.probes:
        if p.category != last_cat:
            console.print()
            console.print(f"[bold]{p.category.upper()}[/bold]")
            last_cat = p.category
        c = colour.get(p.status, "white")
        ic = icon.get(p.status, "?")
        crit = " [dim](critical)[/dim]" if p.critical else ""
        console.print(f"  [{c}]{ic}[/{c}]  {p.name:22} {p.summary}{crit}")
    console.print()
    code = report.exit_code()
    if code == 0:
        console.print(f"[green]All checks passed in {report.duration_ms}ms.[/green]")
    elif code == 1:
        console.print(
            f"[red]Critical subsystem failure(s) in {report.duration_ms}ms — APEX cannot run reliably.[/red]"
        )
    else:
        console.print(
            f"[yellow]Non-critical failure(s) in {report.duration_ms}ms — APEX will run with reduced capability.[/yellow]"
        )
    sys.exit(code)


# ─────────────────────────────────────────────────────────────────────────
# deliver — place the latest generated Java into the team repo + open IDE
# ─────────────────────────────────────────────────────────────────────────
@cli.command("deliver")
@click.option("--file", "file_path", default=None,
              help="Explicit Java file to deliver. Defaults to the latest in output/generated/.")
@click.option("--feature", default=None,
              help="Override the apex/<feature>/ subdir (default: derived from class name).")
@click.option("--no-ide", is_flag=True, help="Skip opening IntelliJ after delivery.")
@click.option("--dry-run", is_flag=True, help="Print what would happen; don't write or open the IDE.")
def cmd_deliver(file_path: str | None, feature: str | None, no_ide: bool, dry_run: bool) -> None:
    """Place an APEX-generated Java file into the team repo and open it in IntelliJ.

    APEX always writes under the ``apex/`` subpackage so team files are never
    overwritten. Use IntelliJ's Refactor -> Move to relocate the file to its
    final home once you've reviewed it.
    """
    _bootstrap()
    from apex.config import get_config
    from apex.integration.code_deliverer import CodeDeliverer, find_latest_generated

    console = get_console()
    cfg = get_config()

    if file_path:
        target = Path(file_path)
    else:
        target = find_latest_generated(Path(cfg.generated_dir))
        if target is None:
            console.print(f"[red]No .java files under {cfg.generated_dir}[/red]")
            sys.exit(2)
        console.print(f"[dim]Using latest generated file: {target.name}[/dim]")

    deliverer = CodeDeliverer()
    if not deliverer.available:
        console.print("[red]Deliverer disabled — set APEX_LOCAL_REPO_PATH in .env to point at the team repo.[/red]")
        sys.exit(2)

    result = deliverer.deliver_file(
        target, feature=feature, open_ide=not no_ide, dry_run=dry_run,
    )
    if result.error:
        console.print(f"[red]Delivery failed:[/red] {result.error}")
        sys.exit(1)

    verb = "[yellow]Would write[/yellow]" if dry_run else "[green]Wrote[/green]"
    console.print(f"{verb} {result.bytes_written} bytes to:")
    console.print(f"  [bold]{result.target_path}[/bold]")
    console.print(f"  package: {result.target_package}")
    if result.renamed_due_to_conflict:
        console.print(f"  [yellow]renamed to avoid conflict ->[/yellow] {result.final_file_name}")
    if not dry_run and not no_ide:
        if result.ide_opened:
            console.print("  [dim]IntelliJ launched[/dim]")
        elif result.ide_error:
            console.print(f"  [yellow]IDE not opened: {result.ide_error}[/yellow]")


# ─────────────────────────────────────────────────────────────────────────
# shell — boot the tray + local web UI (always-on agentic surface)
# ─────────────────────────────────────────────────────────────────────────
@cli.command("shell")
@click.option("--host", default="127.0.0.1", show_default=True,
              help="Host for the local web UI.")
@click.option("--port", default=7777, show_default=True,
              help="Port for the local web UI.")
@click.option("--no-browser", is_flag=True,
              help="Don't auto-open the dashboard in the default browser.")
@click.option("--no-tray", is_flag=True,
              help="Headless: skip the tray icon (web UI only). Useful over RDP.")
def cmd_shell(host: str, port: int, no_browser: bool, no_tray: bool) -> None:
    """Launch the APEX shell — tray icon + http://localhost:7777 dashboard.

    The tray menu and the dashboard share one in-memory runtime. Submit a
    test case, a plain-English goal, or a DB query from either surface
    and APEX runs it on a background worker thread. Quit from the tray
    to terminate.
    """
    _bootstrap()
    from apex.shell.launcher import launch
    code = launch(host=host, port=port, open_browser=not no_browser, no_tray=no_tray)
    sys.exit(code)


# ─────────────────────────────────────────────────────────────────────────
# db-test — validate DB layer wiring + (optionally) run a query
# ─────────────────────────────────────────────────────────────────────────
@cli.command("db-test")
@click.option("--list-templates", is_flag=True,
              help="Print every JdbcTemplate bean APEX discovered.")
@click.option("--list-queries", is_flag=True,
              help="Print every named query key APEX discovered.")
@click.option("--template", "template", default=None,
              help="JdbcTemplate bean id to execute against.")
@click.option("--query-name", "query_name", default=None,
              help="Named query key from queries XML.")
@click.option("--sql", "sql", default=None,
              help="Raw SELECT/WITH statement (single-statement, read-only).")
@click.option("--param", "params", multiple=True,
              help="key=value parameter binding; repeatable.")
@click.option("--max-rows", default=20, show_default=True,
              help="Cap rows returned (1-10000).")
def cmd_db_test(
    list_templates: bool,
    list_queries: bool,
    template: str | None,
    query_name: str | None,
    sql: str | None,
    params: tuple[str, ...],
    max_rows: int,
) -> None:
    """Inspect the team's DB config and run a single query (read-only).

    Examples:

      apex db-test --list-templates
      apex db-test --list-queries
      apex db-test --template ukpo2JdbcTemplate --sql "SELECT 1"
      apex db-test --template ukpo2JdbcTemplate --query-name getUnitTypes \\
                    --param propId=42
    """
    _bootstrap()
    from apex.agents.db_agent import DBAgent
    from apex.codegen.db_config import DBConfig

    console = get_console()

    try:
        cfg = DBConfig.discover()
    except Exception as exc:
        console.print(f"[red]DBConfig discovery failed: {exc}[/red]")
        sys.exit(2)

    if list_templates:
        templates = sorted(cfg.connections.keys())
        console.print(f"[bold]{len(templates)} JdbcTemplate bean(s):[/bold]")
        for name in templates:
            info = cfg.connections[name]
            console.print(
                f"  • {name}  →  {info.data_source_bean}  "
                f"({info.engine})  {info.url or '(unresolved)'}"
            )
    if list_queries:
        queries = sorted(cfg.queries.keys())
        console.print(f"[bold]{len(queries)} named queries across "
                      f"{len(cfg.queries_by_module)} module(s)[/bold]")
        for mod, keys in sorted(cfg.queries_by_module.items()):
            console.print(f"  [{mod}] {len(keys)} queries")

    if list_templates or list_queries:
        # Listing modes do not execute SQL.
        if not (template and (query_name or sql)):
            return

    if not template:
        console.print(
            "[yellow]Nothing to execute. Pass --template plus --query-name or --sql, "
            "or use --list-templates / --list-queries.[/yellow]"
        )
        return

    if not (query_name or sql):
        console.print("[red]Specify --query-name or --sql.[/red]")
        sys.exit(2)
    if query_name and sql:
        console.print("[red]Specify --query-name OR --sql, not both.[/red]")
        sys.exit(2)

    bindings: dict[str, str] = {}
    for raw in params:
        if "=" not in raw:
            console.print(f"[red]Bad --param {raw!r}; expected key=value.[/red]")
            sys.exit(2)
        k, _, v = raw.partition("=")
        bindings[k.strip()] = v.strip()

    agent = DBAgent(db_config=cfg, session_id="db-test")
    if not agent.available:
        console.print("[red]DBAgent has no usable connections.[/red]")
        sys.exit(2)

    if query_name:
        result = agent.execute_named(
            template=template, query_name=query_name,
            parameters=bindings, max_rows=max_rows,
        )
    else:
        result = agent.execute(
            template=template, sql=sql or "",
            parameters=bindings, max_rows=max_rows,
        )

    status = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(f"{status}  rows={result.row_count}  "
                  f"duration={result.duration_ms}ms  "
                  f"engine={result.engine}"
                  f"{'  (truncated)' if result.truncated else ''}")
    if result.error:
        console.print(f"[red]error:[/red] {result.error}")
    elif result.rows:
        # Pretty-print up to the first 10 rows so the user can sanity-check.
        for row in result.rows[:10]:
            console.print(f"  {row}")
        if len(result.rows) > 10:
            console.print(f"  ... ({len(result.rows) - 10} more rows)")
    console.print(f"[dim]audit: {result.audit_path}[/dim]")
    sys.exit(0 if result.passed else 1)


# ─────────────────────────────────────────────────────────────────────────
# voice — push-to-talk with the new dispatch pipeline ("Hey APEX, run X")
# ─────────────────────────────────────────────────────────────────────────
@cli.command("voice")
@click.option("--wake-loop", is_flag=True,
              help="Stay open and listen for the 'Hey APEX' wake word until Ctrl+C.")
@click.option("--text", "text_override", default=None,
              help="Skip the mic and dispatch this text as if you'd spoken it. For testing.")
def cmd_voice(wake_loop: bool, text_override: str | None) -> None:
    """Voice command — say 'Hey APEX, <goal>' (or any of the supported actions).

    Without flags this is a single push-to-talk cycle: capture, transcribe,
    classify, dispatch, speak acknowledgement. Use --wake-loop to keep the
    process running and listen for 'Hey APEX' continuously.
    """
    _bootstrap()
    from apex.voice.voice_shell import get_voice_shell
    console = get_console()
    shell = get_voice_shell()

    if text_override:
        outcome = shell.dispatch(text_override)
        console.print(
            f"[bold]intent[/bold]={outcome.intent.get('action','?')} "
            f"accepted={outcome.accepted} job={outcome.job_id or '(none)'} "
            f"reason={outcome.reason or '(ok)'}"
        )
        sys.exit(0 if outcome.accepted else 1)

    if wake_loop:
        if not shell.start_wake_loop():
            console.print(
                "[red]Wake loop unavailable — needs OPENAI_API_KEY + speech_recognition + pyaudio.[/red]"
            )
            sys.exit(2)
        console.print(
            "[green]Listening for 'Hey APEX'.[/green]  Ctrl+C to stop."
        )
        try:
            while shell.wake_loop_active:
                import time as _t
                _t.sleep(0.5)
        except KeyboardInterrupt:
            shell.stop_wake_loop()
            console.print("\nStopped.")
        sys.exit(0)

    # Single push-to-talk cycle.
    outcome = shell.push_to_talk()
    console.print(
        f"transcript=[bold]{outcome.transcript or '(empty)'}[/bold]"
    )
    console.print(
        f"intent={outcome.intent.get('action','?')}  accepted={outcome.accepted}  "
        f"job={outcome.job_id or '(none)'}  reason={outcome.reason or '(ok)'}"
    )
    sys.exit(0 if outcome.accepted else 1)


def main() -> None:
    # Configure logging WITH file output BEFORE anything else; otherwise the
    # first get_logger() call would lazy-init without a log_dir and the file
    # handler would never get attached (_CONFIGURED would already be True).
    log_dir = Path(REPO_ROOT) / "output" / "logs"
    configure_logging(log_dir=log_dir)
    log = get_logger("CLI")
    try:
        cli(standalone_mode=True)
    except SystemExit:
        raise
    except Exception as exc:
        log.exception("APEX CLI crashed: %s", exc)
        sys.exit(99)


if __name__ == "__main__":
    main()
