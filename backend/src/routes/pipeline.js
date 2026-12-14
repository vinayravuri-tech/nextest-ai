'use strict'
const express        = require('express')
const router         = express.Router()
const { authenticate } = require('../middleware/auth')
const pipelineCtrl   = require('../controllers/pipelineController')

router.use(authenticate)

// POST /api/pipeline/:projectId/run
router.post('/:projectId/run', pipelineCtrl.run)

// POST /api/pipeline/:projectId/stop
router.post('/:projectId/stop', pipelineCtrl.stop)

// GET /api/pipeline/:projectId/status
router.get('/:projectId/status', pipelineCtrl.status)

// GET /api/pipeline/:projectId/logs
router.get('/:projectId/logs', pipelineCtrl.logs)

module.exports = router
