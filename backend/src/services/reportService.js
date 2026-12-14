'use strict'
// ── reportService.js ─────────────────────────────────────────────────────────
const { query } = require('../db/connection')
const { v4: uuid } = require('uuid')

class ReportService {
  async generate({ projectId, suiteId, executionResults }) {
    const { tests, summary } = executionResults

    // Store in DB (simplified — use test_suites as report source)
    await query(
      'UPDATE test_suites SET status = $1 WHERE id = $2',
      [summary.failed === 0 ? 'completed' : 'failed', suiteId]
    )

    return {
      id:      suiteId,
      summary,
      tests,
      createdAt: new Date().toISOString(),
    }
  }

  async generateHtml(suiteId) {
    const { rows: [suite] } = await query(
      'SELECT ts.*, p.name AS project_name, p.target_url FROM test_suites ts JOIN projects p ON ts.project_id = p.id WHERE ts.id = $1',
      [suiteId]
    )
    const { rows: cases } = await query(
      'SELECT * FROM test_cases WHERE suite_id = $1 ORDER BY created_at',
      [suiteId]
    )

    const passed = cases.filter(c => c.status === 'pass').length
    const failed = cases.filter(c => c.status === 'fail').length
    const pct    = cases.length ? Math.round((passed / cases.length) * 100) : 0

    return `<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>NEXTEST Report — ${suite?.project_name || 'Report'}</title>
<style>
  body{font-family:DM Sans,sans-serif;background:#06060f;color:#ccd6f6;padding:40px;margin:0}
  h1{font-family:Bebas Neue,sans-serif;font-size:48px;letter-spacing:.08em;color:#fff}
  .summary{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:24px 0}
  .stat{background:#0a0a14;border:1px solid #1a1a2e;border-radius:12px;padding:20px;text-align:center}
  .stat-val{font-size:36px;font-weight:bold}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th{padding:10px 14px;text-align:left;color:#3a3a5e;font-size:10px;letter-spacing:.12em;border-bottom:1px solid #1a1a2e}
  td{padding:10px 14px;border-bottom:1px solid #0d0d1a}
  .pass{color:#2ed573}.fail{color:#ff4757}
  .bar{height:6px;background:#1a1a2e;border-radius:3px;overflow:hidden;margin:16px 0}
  .bar-fill{height:100%;border-radius:3px;background:linear-gradient(90deg,#64ffda,#2ed573)}
  .error{background:#160505;border:1px solid #ff475720;border-radius:6px;padding:8px 12px;color:#ff6b81;font-size:11px;font-family:monospace;margin-top:4px}
</style>
</head>
<body>
<h1>NEXTEST REPORT</h1>
<p style="color:#556">Project: ${suite?.project_name} · ${suite?.target_url} · ${new Date().toLocaleString()}</p>
<div class="summary">
  <div class="stat"><div style="color:#556;font-size:10px;letter-spacing:.12em">TOTAL</div><div class="stat-val" style="color:#ccd6f6">${cases.length}</div></div>
  <div class="stat"><div style="color:#556;font-size:10px;letter-spacing:.12em">PASSED</div><div class="stat-val pass">${passed}</div></div>
  <div class="stat"><div style="color:#556;font-size:10px;letter-spacing:.12em">FAILED</div><div class="stat-val fail">${failed}</div></div>
  <div class="stat"><div style="color:#556;font-size:10px;letter-spacing:.12em">PASS RATE</div><div class="stat-val" style="color:${pct>=80?'#2ed573':pct>=60?'#ffd32a':'#ff4757'}">${pct}%</div></div>
</div>
<div class="bar"><div class="bar-fill" style="width:${pct}%"></div></div>
<table>
<thead><tr><th>ID</th><th>TEST NAME</th><th>TYPE</th><th>STATUS</th><th>DURATION</th><th>SCREENSHOT</th></tr></thead>
<tbody>
${cases.map(c => `<tr>
  <td style="color:#64ffda;font-family:monospace">${c.id?.slice(0,8) || '—'}</td>
  <td>${c.name}</td>
  <td><span style="background:#0a0a1a;border:1px solid #1a1a2e;padding:2px 8px;border-radius:4px;font-size:10px">${c.type}</span></td>
  <td class="${c.status}">${c.status === 'pass' ? '✅ PASS' : '❌ FAIL'}</td>
  <td style="color:#556;font-family:monospace">${c.duration_ms ? c.duration_ms + 'ms' : '—'}</td>
  <td>${c.screenshot ? `<a href="${c.screenshot}" style="color:#64ffda;font-family:monospace">view</a>` : '—'}</td>
</tr>${c.error_msg ? `<tr><td colspan="6"><div class="error">⚠ ${c.error_msg}</div></td></tr>` : ''}`).join('')}
</tbody>
</table>
</body>
</html>`
  }
}

module.exports = new ReportService()
