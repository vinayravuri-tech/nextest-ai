'use strict'
const { v4: uuid } = require('uuid')
const { query } = require('../db/connection')
const pipelineService = require('../services/pipelineService')
const queueService = require('../services/queueService')
const logger = require('../utils/logger')

/**
 * POST /api/pipeline/:projectId/run
 * Enqueues the full 6-phase pipeline job
 */
async function run(req, res) {
  const { projectId } = req.params
  const { framework = 'playwright', requirement, analyzeCodebase = false } = req.body

  // Verify project belongs to user
  const { rows } = await query(
    'SELECT id, name, target_url, status FROM projects WHERE id = $1 AND user_id = $2',
    [projectId, req.user.id]
  )
  if (!rows.length) return res.status(404).json({ success: false, error: 'Project not found' })

  const project = rows[0]
  if (project.status === 'analyzing' || project.status === 'executing') {
    return res.status(409).json({ success: false, error: 'Pipeline already running' })
  }

  // Update project status
  await query(
    "UPDATE projects SET status = 'analyzing', updated_at = NOW() WHERE id = $1",
    [projectId]
  )

  // Emit pipeline started event via Socket.IO
  const io = req.app.get('io')
  io.to(`project:${projectId}`).emit('pipeline:started', { projectId })

  console.log(`[PIPELINE CONTROLLER] Inbound Run request mapped to Project: ${project.name} (${projectId}). Enqueuing to queueService...`);

  // Enqueue the pipeline job (runs async)
  const jobId = await queueService.enqueuePipeline({
    projectId,
    userId: req.user.id,
    targetUrl: project.target_url,
    framework,
    requirement,
    analyzeCodebase,
    io,
  })

  logger.info(`Pipeline enqueued — project: ${projectId}, job: ${jobId}`)

  res.json({ success: true, jobId, message: 'Pipeline started' })
}

/**
 * POST /api/pipeline/:projectId/stop
 */
async function stop(req, res) {
  const { projectId } = req.params
  await queueService.cancelPipeline(projectId)
  await query(
    "UPDATE projects SET status = 'idle', updated_at = NOW() WHERE id = $1",
    [projectId]
  )
  const io = req.app.get('io')
  io.to(`project:${projectId}`).emit('pipeline:stopped', { projectId })
  res.json({ success: true, message: 'Pipeline stopped' })
}

/**
 * GET /api/pipeline/:projectId/status
 */
async function status(req, res) {
  const { projectId } = req.params
  const { rows } = await query(
    'SELECT id, status, updated_at FROM projects WHERE id = $1 AND user_id = $2',
    [projectId, req.user.id]
  )
  if (!rows.length) return res.status(404).json({ success: false, error: 'Not found' })
  res.json({ success: true, status: rows[0].status, updatedAt: rows[0].updated_at })
}

/**
 * GET /api/pipeline/:projectId/logs
 */
async function logs(req, res) {
  const { projectId } = req.params
  const { limit = 200 } = req.query
  const { rows } = await query(
    'SELECT phase, message, level, created_at FROM pipeline_logs WHERE project_id = $1 ORDER BY created_at DESC LIMIT $2',
    [projectId, parseInt(limit)]
  )
  res.json({ success: true, logs: rows.reverse() })
}

module.exports = { run, stop, status, logs }
