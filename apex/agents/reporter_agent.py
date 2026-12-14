"""ReporterAgent — bundles the three audience reports + the HTML dashboard.

The three reports are generated in parallel via threads (each is an
independent Sonnet call; running them sequentially adds ~3-5s of avoidable
latency at the end of every run). The HTML dashboard is then built from
the bundled output and persisted alongside the run JSON.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.config import get_config
from apex.models.apex_report import ApexReport
from apex.models.apex_run_result import ApexRunResult
from apex.reporting.engineering_report import EngineeringReportWriter
from apex.reporting.html_builder import HtmlDashboardBuilder
from apex.reporting.leadership_report import LeadershipReportWriter
from apex.reporting.product_report import ProductReportWriter
from apex.reporting.screenshot_annotator import ScreenshotAnnotator
from apex.utils.logger import get_logger


class ReporterAgent:
    """Generates leadership / engineering / product reports + HTML dashboard."""

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        leadership: Optional[LeadershipReportWriter] = None,
        engineering: Optional[EngineeringReportWriter] = None,
        product: Optional[ProductReportWriter] = None,
        html_builder: Optional[HtmlDashboardBuilder] = None,
        annotator: Optional[ScreenshotAnnotator] = None,
    ):
        self.cfg = get_config()
        self.log = get_logger("REPORTER")
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.leadership = leadership or LeadershipReportWriter(sonnet=self.sonnet)
        self.engineering = engineering or EngineeringReportWriter(sonnet=self.sonnet)
        self.product = product or ProductReportWriter(sonnet=self.sonnet)
        self.html_builder = html_builder or HtmlDashboardBuilder()
        self.annotator = annotator or ScreenshotAnnotator()

    def generate(self, run_result: ApexRunResult) -> ApexReport:
        # ── Visual annotation: produce annotated companion screenshots
        # for the dashboard. Color-coded borders + status badges + selector
        # overlays make the dashboard self-explanatory at-a-glance.
        # Best-effort — failures here are non-fatal.
        self._annotate_screenshots(run_result)

        run_dict = run_result.to_dict()

        self.log.info("Generating three audience reports in parallel...")
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_lead = pool.submit(self.leadership.write, run_dict)
            f_eng = pool.submit(self.engineering.write, run_dict)
            f_prod = pool.submit(self.product.write, run_dict)
            leadership_md = f_lead.result()
            engineering_md = f_eng.result()
            product_md = f_prod.result()

        self.log.info("Building HTML dashboard...")
        html = self.html_builder.build(
            run_dict=run_dict,
            leadership_md=leadership_md,
            engineering_md=engineering_md,
            product_md=product_md,
        )

        # Persist alongside the run JSON.
        html_path = Path(self.cfg.reports_dir) / f"{run_result.session_id}.html"
        html_path.write_text(html, encoding="utf-8")
        self.log.info("Wrote dashboard %s (%d KB)", html_path, len(html) // 1024)

        report = ApexReport(
            leadership_markdown=leadership_md,
            engineering_markdown=engineering_md,
            product_markdown=product_md,
            html_dashboard=html,
            html_path=str(html_path),
            json_path=run_result.report_json_path,
        )
        run_result.report_html_path = str(html_path)
        return report

    # ─────────────────────────────────────────────────────────────────────
    # Visual annotation
    # ─────────────────────────────────────────────────────────────────────
    def _annotate_screenshots(self, run_result: ApexRunResult) -> None:
        """For each step, emit an annotated companion screenshot with
        status badges + selector overlay. Rewrites ``screenshot_post_path``
        on the step to point at the annotated version so the HTML dashboard
        picks it up automatically.
        """
        from pathlib import Path as _Path
        annotated_count = 0
        for step in run_result.execution_log.steps:
            target = step.screenshot_post_path or step.screenshot_path
            if not target:
                continue
            src = _Path(target)
            if not src.exists():
                continue
            note = ""
            if step.recovered_after_heal:
                note = f"healed → {step.selector_used[:60]}"
            elif step.selector_healed:
                note = f"selector healed; verify pending"
            try:
                annotated = self.annotator.annotate(
                    source_path=src,
                    step_number=step.step_number,
                    passed=step.passed,
                    action=step.action,
                    selector=step.selector_used,
                    healed=step.selector_healed,
                    recovered=step.recovered_after_heal,
                    note=note,
                )
            except Exception as exc:
                self.log.debug("Annotation failed for step %d: %s", step.step_number, exc)
                continue
            if annotated is not None:
                # Point the dashboard at the annotated version so it surfaces
                # by default; the original raw shot is still on disk if a
                # reviewer wants pixel-perfect evidence.
                step.screenshot_post_path = str(annotated)
                annotated_count += 1
        if annotated_count:
            self.log.info("Annotated %d step screenshot(s) for the dashboard", annotated_count)
