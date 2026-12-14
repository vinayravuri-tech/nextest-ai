'use strict'
const express = require('express')
const reportsRouter = express.Router()
const suitesRouter  = express.Router()
const archiver      = require('archiver')
const { authenticate } = require('../middleware/auth')
const { query }   = require('../db/connection')
const reportService = require('../services/reportService')

// ── REPORTS ───────────────────────────────────────────────────────────────────
reportsRouter.use(authenticate)

reportsRouter.get('/', async (req, res) => {
  const { rows } = await query(
    `SELECT ts.*, p.name AS project_name, p.target_url,
       COUNT(tc.id) AS total_tests,
       SUM(CASE WHEN tc.status = 'pass' THEN 1 ELSE 0 END) AS passed,
       SUM(CASE WHEN tc.status = 'fail' THEN 1 ELSE 0 END) AS failed
     FROM test_suites ts
     JOIN projects p ON ts.project_id = p.id
     LEFT JOIN test_cases tc ON tc.suite_id = ts.id
     WHERE p.user_id = $1
     GROUP BY ts.id, p.name, p.target_url
     ORDER BY ts.created_at DESC`,
    [req.user.id]
  )
  res.json({ success: true, reports: rows })
})

reportsRouter.get('/:id', async (req, res) => {
  const { rows: [suite] } = await query(
    `SELECT ts.*, p.name AS project_name, p.target_url
     FROM test_suites ts JOIN projects p ON ts.project_id = p.id
     WHERE ts.id = $1 AND p.user_id = $2`,
    [req.params.id, req.user.id]
  )
  if (!suite) return res.status(404).json({ success: false, error: 'Report not found' })

  const { rows: cases } = await query(
    'SELECT * FROM test_cases WHERE suite_id = $1 ORDER BY created_at',
    [req.params.id]
  )
  res.json({ success: true, report: { ...suite, tests: cases } })
})

reportsRouter.get('/:id/html', authenticate, async (req, res) => {
  const html = await reportService.generateHtml(req.params.id)
  res.setHeader('Content-Type', 'text/html')
  res.setHeader('Content-Disposition', `attachment; filename="nextest-report-${req.params.id}.html"`)
  res.send(html)
})

reportsRouter.get('/:id/json', authenticate, async (req, res) => {
  const { rows: [suite] } = await query('SELECT * FROM test_suites WHERE id = $1', [req.params.id])
  const { rows: cases }   = await query('SELECT * FROM test_cases WHERE suite_id = $1', [req.params.id])
  res.setHeader('Content-Disposition', `attachment; filename="nextest-report-${req.params.id}.json"`)
  res.json({ suite, tests: cases, generatedAt: new Date() })
})

// ── SUITES ────────────────────────────────────────────────────────────────────
suitesRouter.use(authenticate)

suitesRouter.get('/:projectId', async (req, res) => {
  const { rows } = await query(
    `SELECT ts.*,
       COUNT(tc.id) AS total_tests,
       SUM(CASE WHEN tc.status = 'pass' THEN 1 ELSE 0 END) AS passed,
       SUM(CASE WHEN tc.status = 'fail' THEN 1 ELSE 0 END) AS failed
     FROM test_suites ts
     LEFT JOIN test_cases tc ON tc.suite_id = ts.id
     WHERE ts.project_id = $1
     GROUP BY ts.id ORDER BY ts.created_at DESC`,
    [req.params.projectId]
  )
  res.json({ success: true, suites: rows })
})

suitesRouter.get('/detail/:suiteId', async (req, res) => {
  const { rows: [suite] } = await query('SELECT * FROM test_suites WHERE id = $1', [req.params.suiteId])
  if (!suite) return res.status(404).json({ success: false, error: 'Suite not found' })
  const { rows: cases }   = await query('SELECT * FROM test_cases WHERE suite_id = $1 ORDER BY created_at', [req.params.suiteId])
  const { rows: scripts } = await query('SELECT file_path, content FROM generated_scripts WHERE suite_id = $1', [req.params.suiteId])
  res.json({ success: true, suite: { ...suite, tests: cases, scripts } })
})

suitesRouter.get('/:suiteId/download', authenticate, async (req, res) => {
  const { rows: scripts } = await query(
    'SELECT file_path, content FROM generated_scripts WHERE suite_id = $1',
    [req.params.suiteId]
  )
  if (!scripts.length) return res.status(404).json({ success: false, error: 'No scripts found' })

  res.setHeader('Content-Type', 'application/zip')
  res.setHeader('Content-Disposition', `attachment; filename="nextest-suite-${req.params.suiteId}.zip"`)

  const archive = archiver('zip', { zlib: { level: 9 } })
  archive.pipe(res)
  for (const s of scripts) {
    archive.append(s.content, { name: s.file_path })
  }
  await archive.finalize()
})

module.exports = { reportsRoutes: reportsRouter, suitesRoutes: suitesRouter }
