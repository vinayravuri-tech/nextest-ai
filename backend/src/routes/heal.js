'use strict'
/**
 * Self-Healing Selector API — PentAGI-inspired self-repair
 * POST /api/heal/selector  → AI finds best replacement for broken selector
 * GET  /api/heal/:projectId/history → past healings
 * GET  /api/heal/:projectId/memory  → agent memories for this project
 */
const router    = require('express').Router()
const { authenticate } = require('../middleware/auth')
const aiService = require('../services/aiService')
const { query } = require('../db/connection')

router.post('/selector', authenticate, async (req, res) => {
  const { projectId, brokenSelector, domSnapshot, elementPurpose } = req.body
  if (!brokenSelector) return res.status(400).json({ success: false, error: 'brokenSelector required' })
  const healing = await aiService.healSelector({ projectId, brokenSelector, domSnapshot, elementPurpose })
  res.json({ success: true, healing })
})

router.get('/:projectId/history', authenticate, async (req, res) => {
  const rows = await query(
    'SELECT * FROM selector_healings WHERE project_id=$1 ORDER BY created_at DESC LIMIT 50',
    [req.params.projectId]
  )
  res.json({ success: true, healings: rows.rows })
})

router.get('/:projectId/memory', authenticate, async (req, res) => {
  const { type = 'pattern', limit = 20 } = req.query
  const memories = await aiService.recallMemories(req.params.projectId, type, parseInt(limit))
  res.json({ success: true, memories })
})

module.exports = router
