"""HtmlDashboardBuilder — single-file, self-contained HTML run report.

Design choices:
  - One HTML file with embedded CSS + JS — no external CDN, works offline.
  - Dark theme (GitHub-style) so it's pleasant to read on any monitor.
  - Six tabs per the spec: Summary, Steps, Bugs, Generated Java,
    Three Reports, Memory & Prediction.
  - Screenshots are embedded as base64 data URLs so the dashboard stays
    portable (you can send a single .html and it still renders evidence).
  - Markdown reports are converted to HTML via a tiny in-house converter
    that handles only the patterns the report prompts produce — keeps us
    free of an extra dependency.
"""
from __future__ import annotations

import base64
import html
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.utils.logger import get_logger


_FENCE_RE = re.compile(r"```(\w+)?\n(.*?)\n```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def md_to_html(text: str) -> str:
    """Tiny Markdown→HTML converter. Handles only the patterns our report
    prompts emit: H1-H4, bold, inline code, fenced code blocks, links, bullets,
    paragraphs. Anything else passes through HTML-escaped."""
    if not text:
        return ""
    placeholders: List[str] = []

    def stash(replacement: str) -> str:
        placeholders.append(replacement)
        return f"\x00PH{len(placeholders) - 1}\x00"

    # Stash fenced code blocks first so their contents aren't mangled.
    def fence_repl(m: re.Match[str]) -> str:
        lang = (m.group(1) or "").strip()
        body = html.escape(m.group(2))
        cls = f' class="lang-{html.escape(lang)}"' if lang else ""
        return stash(f'<pre><code{cls}>{body}</code></pre>')

    text = _FENCE_RE.sub(fence_repl, text)

    # HTML-escape everything else. Then re-inflate.
    out: List[str] = []
    paragraph: List[str] = []
    in_list = False

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    def flush_paragraph() -> None:
        if paragraph:
            out.append("<p>" + " ".join(paragraph) + "</p>")
            paragraph.clear()

    for raw_line in text.splitlines():
        line = raw_line.rstrip()

        if "\x00PH" in line:
            flush_paragraph(); close_list()
            for token in re.split(r"(\x00PH\d+\x00)", line):
                m = re.fullmatch(r"\x00PH(\d+)\x00", token)
                out.append(placeholders[int(m.group(1))] if m else _inline(html.escape(token)))
            continue

        if not line.strip():
            flush_paragraph(); close_list()
            continue

        # Headers
        h = re.match(r"^(#{1,4})\s+(.*)$", line)
        if h:
            flush_paragraph(); close_list()
            level = len(h.group(1))
            out.append(f"<h{level}>{_inline(html.escape(h.group(2)))}</h{level}>")
            continue

        # Bullets — flat one-level lists are enough for our prompts.
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if bullet:
            flush_paragraph()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(html.escape(bullet.group(1)))}</li>")
            continue

        # Numbered lists — render as <ol> if we're not already in a <ul>.
        numbered = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if numbered:
            flush_paragraph()
            if not in_list:
                out.append("<ol>")
                in_list = "ol"  # type: ignore[assignment]
            out.append(f"<li>{_inline(html.escape(numbered.group(1)))}</li>")
            continue

        close_list()
        paragraph.append(_inline(html.escape(line)))

    flush_paragraph(); close_list()
    return "\n".join(out)


def _inline(escaped: str) -> str:
    """Apply inline-style replacements to already-HTML-escaped text."""
    out = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    out = _INLINE_CODE_RE.sub(r"<code>\1</code>", out)
    out = _LINK_RE.sub(r'<a href="\2" target="_blank" rel="noopener">\1</a>', out)
    return out


# ──────────────────────────────────────────────────────────────────────────
# Builder
# ──────────────────────────────────────────────────────────────────────────
class HtmlDashboardBuilder:
    """Renders an APEX run as a single self-contained HTML page."""

    def __init__(self) -> None:
        self.log = get_logger("REPORTER-HTML")

    def build(
        self,
        *,
        run_dict: Dict[str, Any],
        leadership_md: str,
        engineering_md: str,
        product_md: str,
    ) -> str:
        ctx = {
            "session_id": run_dict.get("session_id", ""),
            "tc": run_dict.get("test_case", {}) or {},
            "totals": run_dict.get("totals", {}) or {},
            "duration_seconds": run_dict.get("duration_seconds", 0),
            "goal_achieved": run_dict.get("goal_achieved", False),
            "timestamp": run_dict.get("timestamp", ""),
            "video_path": (run_dict.get("execution_log") or {}).get("video_path", ""),
            "exploratory_ideas": (run_dict.get("execution_log") or {}).get("exploratory_ideas", []) or [],
            "console_errors": (run_dict.get("execution_log") or {}).get("console_errors", []) or [],
            "steps": (run_dict.get("execution_log") or {}).get("steps", []) or [],
            "bugs": run_dict.get("bugs_found", []) or [],
            "generated_script": run_dict.get("generated_script") or {},
            "prediction": run_dict.get("prediction_result") or {},
            "leadership_html": md_to_html(leadership_md),
            "engineering_html": md_to_html(engineering_md),
            "product_html": md_to_html(product_md),
        }
        return _render(ctx)

    @staticmethod
    def screenshot_data_uri(path: Optional[str]) -> str:
        """Read a screenshot file and return a data:image/png;base64 URI, or ''."""
        if not path:
            return ""
        p = Path(path)
        if not p.exists() or p.is_dir():
            return ""
        try:
            data = base64.b64encode(p.read_bytes()).decode("ascii")
            return f"data:image/png;base64,{data}"
        except OSError:
            return ""


# ──────────────────────────────────────────────────────────────────────────
# Renderer (no Jinja so we don't pull yet another dep into Phase 3 minimal)
# ──────────────────────────────────────────────────────────────────────────
def _render(ctx: Dict[str, Any]) -> str:
    tc = ctx["tc"]
    totals = ctx["totals"]
    pred = ctx["prediction"] or {}
    gscript = ctx["generated_script"] or {}

    # Embed screenshots as data URIs so the dashboard remains portable.
    step_rows = []
    for step in ctx["steps"]:
        pre_uri = HtmlDashboardBuilder.screenshot_data_uri(step.get("screenshot_path"))
        post_uri = HtmlDashboardBuilder.screenshot_data_uri(step.get("screenshot_post_path"))
        verdict_class = "pass" if step.get("passed") else "fail"
        anomalies = "<br>".join(html.escape(a) for a in (step.get("anomalies") or []))
        step_rows.append(f"""
<tr class="{verdict_class}">
  <td class="num">{html.escape(str(step.get('step_number', '')))}</td>
  <td>
    <div class="step-title">{html.escape(step.get('description', '') or '')}</div>
    <div class="step-meta">
      action <code>{html.escape(step.get('action') or '')}</code>
      &nbsp;·&nbsp; {step.get('duration_ms', 0)}ms
      &nbsp;·&nbsp; UX {step.get('frustration_score', 0)}/10
    </div>
    <div class="step-obs">{html.escape(step.get('actual_result') or '')}</div>
    {f'<div class="step-error">{html.escape(step.get("error") or "")}</div>' if step.get('error') else ''}
    {f'<div class="step-anomalies">{anomalies}</div>' if anomalies else ''}
  </td>
  <td class="screens">
    {_screen_thumb(pre_uri, 'pre')}
    {_screen_thumb(post_uri, 'post')}
  </td>
</tr>
""")

    bug_blocks = []
    for bug in ctx["bugs"]:
        sev = (bug.get("severity") or "").upper()
        bug_blocks.append(f"""
<details class="bug sev-{sev.lower()}" open>
  <summary>
    <span class="sev-pill sev-{sev.lower()}">{html.escape(sev)}</span>
    <span class="bug-title">{html.escape(bug.get('title') or '')}</span>
    <span class="bug-conf">conf {bug.get('confidence', 0)}%</span>
  </summary>
  <div class="bug-body">
    <div class="kv"><span>Category</span><span>{html.escape(bug.get('category') or '')}</span></div>
    <div class="kv"><span>Module</span><span>{html.escape(bug.get('affected_module') or '')}</span></div>
    <div class="kv"><span>Affected users</span><span>{bug.get('affected_user_pct', 0)}%</span></div>
    <p>{html.escape(bug.get('description') or '')}</p>
    <p><strong>Expected:</strong> {html.escape(bug.get('expected') or '')}</p>
    <p><strong>Actual:</strong> {html.escape(bug.get('actual') or '')}</p>
    <p><strong>Root cause hypothesis:</strong> {html.escape(bug.get('root_cause_hypothesis') or '(none)')}</p>
    {_bug_repro(bug.get('steps_to_reproduce') or [])}
    {_screen_thumb(HtmlDashboardBuilder.screenshot_data_uri(bug.get('screenshot_path')), 'evidence', big=True)}
  </div>
</details>
""")

    java_source = gscript.get("java_source") or ""
    review_comments = gscript.get("review_comments") or []
    review_html = "".join(
        f'<li class="rev-{html.escape((c.get("severity") or "info").lower())}">'
        f'<strong>{html.escape((c.get("severity") or "info").upper())}</strong> '
        f'<code>{html.escape(c.get("line_reference") or "")}</code> — '
        f'{html.escape(c.get("comment") or "")}'
        f'<div class="rev-sugg">{html.escape(c.get("suggestion") or "")}</div></li>'
        for c in review_comments
    )

    ideas_html = "".join(f"<li>{html.escape(i)}</li>" for i in ctx["exploratory_ideas"])
    console_html = "".join(f"<li><code>{html.escape(e)}</code></li>" for e in ctx["console_errors"])

    summary_status = "Goal achieved" if ctx["goal_achieved"] else "Issues found"
    status_class = "ok" if ctx["goal_achieved"] else "warn"

    return _SHELL.format(
        session_id=html.escape(ctx["session_id"]),
        tc_id=html.escape(tc.get("id", "")),
        tc_title=html.escape(tc.get("title", "")),
        tc_module=html.escape(tc.get("module", "") or "(unspecified)"),
        timestamp=html.escape(ctx["timestamp"]),
        duration=ctx["duration_seconds"],
        status_label=summary_status,
        status_class=status_class,
        total_steps=totals.get("total_steps", 0),
        passed_steps=totals.get("passed_steps", 0),
        failed_steps=totals.get("failed_steps", 0),
        bug_count=totals.get("bugs", 0),
        critical_count=totals.get("critical_bugs", 0),
        security_count=totals.get("security_findings", 0),
        video_path=html.escape(ctx["video_path"] or "(no video recorded)"),
        step_rows="".join(step_rows) or '<tr><td colspan="3" class="muted">No steps executed.</td></tr>',
        bug_blocks="".join(bug_blocks) or '<div class="muted">No bugs detected.</div>',
        java_source=html.escape(java_source) or "(no script generated)",
        review_html=review_html or '<li class="muted">No review comments.</li>',
        java_class=html.escape(gscript.get("class_name", "")),
        java_confidence=gscript.get("confidence", 0),
        leadership_html=ctx["leadership_html"] or "<p>(unavailable)</p>",
        engineering_html=ctx["engineering_html"] or "<p>(unavailable)</p>",
        product_html=ctx["product_html"] or "<p>(unavailable)</p>",
        ideas_html=ideas_html or '<li class="muted">No exploratory ideas captured.</li>',
        console_html=console_html or '<li class="muted">No console errors captured.</li>',
        prediction_prob=f"{(pred.get('failure_probability') or 0) * 100:.0f}",
        prediction_band=html.escape(pred.get("risk_band", "—")),
        prediction_explanation=html.escape(pred.get("explanation", "") or "Predictor not run for this session."),
    )


def _screen_thumb(uri: str, label: str, *, big: bool = False) -> str:
    if not uri:
        return ""
    klass = "screen big" if big else "screen"
    return (
        f'<figure class="{klass}">'
        f'<img src="{uri}" alt="{html.escape(label)} screenshot">'
        f'<figcaption>{html.escape(label)}</figcaption>'
        f'</figure>'
    )


def _bug_repro(steps: List[str]) -> str:
    if not steps:
        return ""
    items = "".join(f"<li>{html.escape(s)}</li>" for s in steps)
    return f'<div><strong>Repro:</strong><ol class="repro">{items}</ol></div>'


# ──────────────────────────────────────────────────────────────────────────
# Single-file shell (CSS + JS embedded)
# ──────────────────────────────────────────────────────────────────────────
_SHELL = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>APEX run · {session_id}</title>
<style>
:root {{
  --bg: #0d1117;
  --bg-elev: #161b22;
  --bg-elev2: #21262d;
  --border: #30363d;
  --text: #c9d1d9;
  --muted: #8b949e;
  --link: #58a6ff;
  --ok: #3fb950;
  --warn: #d29922;
  --danger: #f85149;
  --sev-critical: #f85149;
  --sev-high: #d29922;
  --sev-medium: #58a6ff;
  --sev-low: #8b949e;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}}
header {{
  padding: 24px 32px;
  border-bottom: 1px solid var(--border);
  background: var(--bg-elev);
}}
header h1 {{ margin: 0 0 4px; font-size: 20px; }}
header .sub {{ color: var(--muted); font-size: 13px; }}
.status {{
  display: inline-block;
  padding: 2px 10px;
  border-radius: 12px;
  font-size: 12px;
  margin-left: 8px;
  vertical-align: middle;
}}
.status.ok {{ background: rgba(63,185,80,.15); color: var(--ok); }}
.status.warn {{ background: rgba(210,153,34,.15); color: var(--warn); }}

nav.tabs {{
  display: flex;
  gap: 0;
  background: var(--bg-elev);
  border-bottom: 1px solid var(--border);
  padding: 0 32px;
  overflow-x: auto;
}}
nav.tabs button {{
  background: transparent;
  border: none;
  color: var(--muted);
  padding: 12px 18px;
  font-size: 14px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
}}
nav.tabs button.active {{
  color: var(--text);
  border-bottom-color: var(--link);
}}
main {{ padding: 24px 32px; }}
section.tab-panel {{ display: none; }}
section.tab-panel.active {{ display: block; }}

.summary-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 12px;
  margin-bottom: 24px;
}}
.summary-grid .card {{
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
}}
.summary-grid .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
.summary-grid .value {{ font-size: 28px; font-weight: 600; margin-top: 4px; }}
.summary-grid .value.bad {{ color: var(--danger); }}
.summary-grid .value.warn {{ color: var(--warn); }}
.summary-grid .value.ok {{ color: var(--ok); }}

table.steps {{
  width: 100%;
  border-collapse: collapse;
  background: var(--bg-elev);
  border-radius: 8px;
  overflow: hidden;
}}
table.steps td {{
  padding: 14px;
  border-top: 1px solid var(--border);
  vertical-align: top;
}}
table.steps tr.pass td.num {{ color: var(--ok); }}
table.steps tr.fail td.num {{ color: var(--danger); }}
table.steps td.num {{ width: 50px; font-size: 24px; font-weight: 600; text-align: center; }}
table.steps td.screens {{ width: 280px; }}
.step-title {{ font-weight: 500; margin-bottom: 4px; }}
.step-meta {{ color: var(--muted); font-size: 12px; margin-bottom: 8px; }}
.step-obs {{ color: var(--text); font-size: 13px; }}
.step-error {{ color: var(--danger); font-size: 12px; margin-top: 6px; font-family: monospace; }}
.step-anomalies {{ color: var(--warn); font-size: 12px; margin-top: 6px; }}

figure.screen {{ margin: 4px 0; }}
figure.screen img {{
  width: 100%;
  max-width: 240px;
  border: 1px solid var(--border);
  border-radius: 4px;
  display: block;
}}
figure.screen.big img {{ max-width: 480px; }}
figure.screen figcaption {{ color: var(--muted); font-size: 11px; margin-top: 2px; }}

details.bug {{
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-left: 4px solid var(--border);
  border-radius: 8px;
  padding: 12px 16px;
  margin-bottom: 12px;
}}
details.bug.sev-critical {{ border-left-color: var(--sev-critical); }}
details.bug.sev-high {{ border-left-color: var(--sev-high); }}
details.bug.sev-medium {{ border-left-color: var(--sev-medium); }}
details.bug.sev-low {{ border-left-color: var(--sev-low); }}
details.bug summary {{ cursor: pointer; font-size: 14px; }}
details.bug .bug-title {{ font-weight: 600; margin-left: 6px; }}
details.bug .bug-conf {{ float: right; color: var(--muted); font-size: 12px; }}
.sev-pill {{
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .04em;
}}
.sev-pill.sev-critical {{ background: rgba(248,81,73,.15); color: var(--sev-critical); }}
.sev-pill.sev-high {{ background: rgba(210,153,34,.15); color: var(--sev-high); }}
.sev-pill.sev-medium {{ background: rgba(88,166,255,.15); color: var(--sev-medium); }}
.sev-pill.sev-low {{ background: rgba(139,148,158,.15); color: var(--sev-low); }}
.bug-body {{ margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 13px; }}
.kv {{ display: flex; gap: 16px; font-size: 12px; color: var(--muted); margin-bottom: 4px; }}
.kv span:first-child {{ width: 120px; }}
ol.repro {{ padding-left: 20px; }}

pre.java {{
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.45;
}}
ul.review {{ list-style: none; padding: 0; }}
ul.review li {{
  padding: 8px 12px;
  margin-bottom: 6px;
  background: var(--bg-elev);
  border-left: 3px solid var(--border);
  border-radius: 4px;
}}
ul.review li.rev-blocker {{ border-left-color: var(--danger); }}
ul.review li.rev-major {{ border-left-color: var(--warn); }}
ul.review li.rev-minor {{ border-left-color: var(--link); }}
.rev-sugg {{ color: var(--muted); font-size: 12px; margin-top: 4px; }}

.report-grid {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; }}
.report-grid > div {{
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  font-size: 13.5px;
}}
.report-grid h2 {{ margin-top: 0; font-size: 15px; color: var(--link); }}
.report-grid h3 {{ font-size: 14px; margin-top: 16px; }}
.report-grid pre {{ background: var(--bg); padding: 8px; border-radius: 4px; overflow-x: auto; }}
.report-grid code {{ background: var(--bg); padding: 1px 4px; border-radius: 3px; font-size: 12px; }}

.muted {{ color: var(--muted); font-style: italic; }}
code {{ font-family: "SFMono-Regular", Consolas, monospace; }}
</style>
</head>
<body>

<header>
  <h1>APEX · {tc_id} <span class="status {status_class}">{status_label}</span></h1>
  <div class="sub">{tc_title} · module {tc_module} · session {session_id} · {timestamp} · {duration}s</div>
</header>

<nav class="tabs">
  <button class="active" data-tab="summary">Summary</button>
  <button data-tab="steps">Steps</button>
  <button data-tab="bugs">Bugs</button>
  <button data-tab="java">Generated Java</button>
  <button data-tab="reports">Reports</button>
  <button data-tab="meta">Memory & Prediction</button>
</nav>

<main>

<section class="tab-panel active" id="tab-summary">
  <div class="summary-grid">
    <div class="card"><div class="label">Total steps</div><div class="value">{total_steps}</div></div>
    <div class="card"><div class="label">Passed</div><div class="value ok">{passed_steps}</div></div>
    <div class="card"><div class="label">Failed</div><div class="value bad">{failed_steps}</div></div>
    <div class="card"><div class="label">Bugs</div><div class="value warn">{bug_count}</div></div>
    <div class="card"><div class="label">Critical</div><div class="value bad">{critical_count}</div></div>
    <div class="card"><div class="label">Security findings</div><div class="value">{security_count}</div></div>
  </div>
  <div class="card" style="background:var(--bg-elev);border:1px solid var(--border);border-radius:8px;padding:16px;">
    <h3 style="margin-top:0">Session video</h3>
    <p class="muted">{video_path}</p>
  </div>
</section>

<section class="tab-panel" id="tab-steps">
  <table class="steps">
    <tbody>{step_rows}</tbody>
  </table>
</section>

<section class="tab-panel" id="tab-bugs">
  {bug_blocks}
</section>

<section class="tab-panel" id="tab-java">
  <h2 style="margin-top:0">{java_class} <span class="muted">· confidence {java_confidence}%</span></h2>
  <pre class="java"><code>{java_source}</code></pre>
  <h3>AI + deterministic review</h3>
  <ul class="review">{review_html}</ul>
</section>

<section class="tab-panel" id="tab-reports">
  <div class="report-grid">
    <div><h2>Leadership</h2>{leadership_html}</div>
    <div><h2>Engineering</h2>{engineering_html}</div>
    <div><h2>Product / UX</h2>{product_html}</div>
  </div>
</section>

<section class="tab-panel" id="tab-meta">
  <h2 style="margin-top:0">Failure prediction</h2>
  <p>Probability: <strong>{prediction_prob}%</strong> · band <strong>{prediction_band}</strong></p>
  <p class="muted">{prediction_explanation}</p>

  <h2>Exploratory ideas (not executed)</h2>
  <ul>{ideas_html}</ul>

  <h2>Console errors</h2>
  <ul>{console_html}</ul>
</section>

</main>

<script>
document.querySelectorAll('nav.tabs button').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('nav.tabs button').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('section.tab-panel').forEach(s => s.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
  }});
}});
</script>
</body>
</html>
"""
