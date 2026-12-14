'use strict'
const express = require('express')
const router = express.Router()
const { authenticate } = require('../middleware/auth')
const { query } = require('../db/connection')
const Joi = require('joi')

const projectSchema = Joi.object({
  name: Joi.string().min(1).max(255).required(),
  targetUrl: Joi.string().uri().required(),
  framework: Joi.string().valid('playwright', 'python-playwright', 'python-selenium', 'java-selenium', 'java-playwright').default('playwright'),
  requirement: Joi.string().allow('').optional(),
  repoUrl: Joi.string().uri().allow('').optional(),
  repoBranch: Joi.string().default('main'),
})

router.use(authenticate)

// GET /api/projects
router.get('/', async (req, res) => {
  // Demo user has no DB row; avoid passing non-UUID to query
  if (req.user.id === 'demo-user') {
    return res.json({ success: true, projects: [] })
  }
  const { rows } = await query(
    `SELECT p.*, 
       (SELECT COUNT(*) FROM test_suites ts WHERE ts.project_id = p.id) AS suite_count,
       (SELECT COUNT(*) FROM test_cases tc JOIN test_suites ts2 ON tc.suite_id = ts2.id WHERE ts2.project_id = p.id) AS total_tests
     FROM projects p WHERE p.user_id = $1 ORDER BY p.updated_at DESC`,
    [req.user.id]
  )
  res.json({ success: true, projects: rows })
})

// GET /api/projects/:id
router.get('/:id', async (req, res) => {
  if (req.user.id === 'demo-user') {
    return res.status(404).json({ success: false, error: 'Project not found' })
  }
  const { rows } = await query(
    `SELECT p.*,
       json_agg(DISTINCT ts.*) FILTER (WHERE ts.id IS NOT NULL) AS suites
     FROM projects p
     LEFT JOIN test_suites ts ON ts.project_id = p.id
     WHERE p.id = $1 AND p.user_id = $2
     GROUP BY p.id`,
    [req.params.id, req.user.id]
  )
  if (!rows.length) return res.status(404).json({ success: false, error: 'Project not found' })
  res.json({ success: true, project: rows[0] })
})

// POST /api/projects
router.post('/', async (req, res) => {
  if (req.user.id === 'demo-user') {
    return res.status(400).json({ success: false, error: 'Register and sign in to create projects' })
  }
  const { error, value } = projectSchema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })

  const { rows: [project] } = await query(
    `INSERT INTO projects (user_id, name, target_url, framework, requirement, repo_url, repo_branch)
     VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING *`,
    [req.user.id, value.name, value.targetUrl, value.framework,
    value.requirement || null, value.repoUrl || null, value.repoBranch]
  )
  res.status(201).json({ success: true, project })
})

// PUT /api/projects/:id
router.put('/:id', async (req, res) => {
  if (req.user.id === 'demo-user') {
    return res.status(404).json({ success: false, error: 'Not found' })
  }
  const { name, requirement } = req.body
  const { rows: [project] } = await query(
    `UPDATE projects SET name = COALESCE($1, name), requirement = COALESCE($2, requirement),
     updated_at = NOW() WHERE id = $3 AND user_id = $4 RETURNING *`,
    [name, requirement, req.params.id, req.user.id]
  )
  if (!project) return res.status(404).json({ success: false, error: 'Not found' })
  res.json({ success: true, project })
})

// DELETE /api/projects/:id
router.delete('/:id', async (req, res) => {
  if (req.user.id === 'demo-user') {
    return res.status(404).json({ success: false, error: 'Not found' })
  }
  const { rowCount } = await query(
    'DELETE FROM projects WHERE id = $1 AND user_id = $2',
    [req.params.id, req.user.id]
  )
  if (!rowCount) return res.status(404).json({ success: false, error: 'Not found' })
  res.json({ success: true })
})

module.exports = router
