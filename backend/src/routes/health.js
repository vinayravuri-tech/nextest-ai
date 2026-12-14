'use strict'
const express = require('express')
const router  = express.Router()
const { query } = require('../db/connection')
const { getRedis } = require('../db/redis')

router.get('/', async (req, res) => {
  const checks = { api: 'ok', db: 'unknown', redis: 'unknown' }
  try { await query('SELECT 1'); checks.db = 'ok' } catch { checks.db = 'error' }
  try { await getRedis().ping(); checks.redis = 'ok' } catch { checks.redis = 'error' }

  const healthy = Object.values(checks).every(v => v === 'ok')
  res.status(healthy ? 200 : 503).json({
    status:    healthy ? 'healthy' : 'degraded',
    checks,
    version:   process.env.npm_package_version || '1.0.0',
    timestamp: new Date().toISOString(),
  })
})

module.exports = router
