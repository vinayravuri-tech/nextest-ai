'use strict'
/**
 * Enhanced AI Features Routes
 * - Visual Regression Testing
 * - Requirement Analysis
 * - Self-Healing Selectors
 */
const express = require('express')
const router = express.Router()
const visualRegressionService = require('../services/visualRegressionService')
const requirementAnalyzerService = require('../services/requirementAnalyzerService')
const aiService = require('../services/aiService')
const { authenticate } = require('../middleware/auth')

// ── Visual Regression Routes ──────────────────────────────────────────────────

/**
 * POST /api/visual/baseline
 * Save baseline screenshot for visual testing
 */
router.post('/visual/baseline', authenticate, async (req, res) => {
  try {
    const { testId, screenshotPath } = req.body
    const baselinePath = await visualRegressionService.saveBaseline(testId, screenshotPath)
    res.json({ success: true, baselinePath })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/visual/test
 * Run visual regression test
 */
router.post('/visual/test', authenticate, async (req, res) => {
  try {
    const { testId, screenshotPath, context } = req.body
    const result = await visualRegressionService.runVisualTest(testId, screenshotPath, context)
    res.json({ success: true, result })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * PUT /api/visual/baseline/:testId
 * Update baseline after review
 */
router.put('/visual/baseline/:testId', authenticate, async (req, res) => {
  try {
    const { testId } = req.params
    const { screenshotPath } = req.body
    const baselinePath = await visualRegressionService.updateBaseline(testId, screenshotPath)
    res.json({ success: true, baselinePath })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * GET /api/visual/baseline/:testId
 * Get baseline screenshot path
 */
router.get('/visual/baseline/:testId', authenticate, async (req, res) => {
  try {
    const { testId } = req.params
    const baselinePath = await visualRegressionService.getBaseline(testId)
    res.json({ success: true, baselinePath })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

// ── Requirement Analysis Routes ───────────────────────────────────────────────

/**
 * POST /api/requirements/analyze
 * Analyze user requirement and extract structured test data
 */
router.post('/requirements/analyze', authenticate, async (req, res) => {
  try {
    const { requirement, projectId } = req.body
    const analysis = await requirementAnalyzerService.analyzeRequirement(requirement, projectId)
    res.json({ success: true, analysis })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/requirements/scenarios
 * Extract test scenarios from requirement
 */
router.post('/requirements/scenarios', authenticate, async (req, res) => {
  try {
    const { requirement, projectId } = req.body
    const scenarios = await requirementAnalyzerService.extractScenarios(requirement, { projectId })
    res.json({ success: true, scenarios })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/requirements/risk
 * Assess risk level of requirement
 */
router.post('/requirements/risk', authenticate, async (req, res) => {
  try {
    const { requirement } = req.body
    const risk = await requirementAnalyzerService.assessRisk(requirement)
    res.json({ success: true, risk })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/requirements/acceptance-criteria
 * Generate acceptance criteria from requirement
 */
router.post('/requirements/acceptance-criteria', authenticate, async (req, res) => {
  try {
    const { requirement } = req.body
    const criteria = await requirementAnalyzerService.generateAcceptanceCriteria(requirement)
    res.json({ success: true, criteria })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/requirements/test-types
 * Map requirement to test types
 */
router.post('/requirements/test-types', authenticate, async (req, res) => {
  try {
    const { requirement } = req.body
    const testTypes = requirementAnalyzerService.mapToTestTypes(requirement)
    res.json({ success: true, testTypes })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * POST /api/requirements/data-requirements
 * Extract data requirements for data-driven testing
 */
router.post('/requirements/data-requirements', authenticate, async (req, res) => {
  try {
    const { requirement } = req.body
    const dataFields = requirementAnalyzerService.extractDataRequirements(requirement)
    res.json({ success: true, dataFields })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

// ── Self-Healing Selector Routes ──────────────────────────────────────────────

/**
 * POST /api/selectors/heal
 * Heal broken selector using AI
 */
router.post('/selectors/heal', authenticate, async (req, res) => {
  try {
    const { projectId, brokenSelector, domSnapshot, elementPurpose } = req.body
    const result = await aiService.healSelector({
      projectId,
      brokenSelector,
      domSnapshot,
      elementPurpose
    })
    res.json({ success: true, result })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

/**
 * GET /api/selectors/healings/:projectId
 * Get healing history for project
 */
router.get('/selectors/healings/:projectId', authenticate, async (req, res) => {
  try {
    const { projectId } = req.params
    const { query } = require('../db/connection')
    const result = await query(
      'SELECT * FROM selector_healings WHERE project_id = $1 ORDER BY created_at DESC LIMIT 50',
      [projectId]
    )
    res.json({ success: true, healings: result.rows })
  } catch (err) {
    res.status(500).json({ error: err.message })
  }
})

module.exports = router
