'use strict'
const express = require('express')
const { authenticate } = require('../middleware/auth')
const aiService = require('../services/aiService')

const router = express.Router()

/**
 * GET /api/ai/status
 * Returns active provider/model configuration + optional connectivity check.
 * Query params:
 *  - ping=true  -> perform lightweight ping (may call provider)
 */
router.get('/ai/status', authenticate, async (req, res) => {
  const cfg = aiService.getLLMRuntimeConfig()
  const ping = String(req.query.ping || '').toLowerCase() === 'true'

  let pingResult = null
  if (ping) pingResult = await aiService.pingLLM({ timeoutMs: 8000 })

  res.json({
    success: true,
    status: {
      ...cfg,
      // never return secrets
      hasApiKey: cfg.hasApiKey,
      hasHfToken: cfg.hasHfToken,
      model: cfg.model || null,
      baseUrl: cfg.baseUrl || null,
    },
    ping: pingResult,
    timestamp: new Date().toISOString(),
  })
})

module.exports = router

