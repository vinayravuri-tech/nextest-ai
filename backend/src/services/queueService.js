'use strict'
const pipelineService = require('./pipelineService')
const logger = require('../utils/logger')

let _io = null  // Store io reference at module level — NOT in queue job data

async function initQueues(io) {
  _io = io  // Store for use by the inline runner
  logger.info('Pipeline queue: running in inline mode (Bull disabled for debugging)')
}

async function enqueuePipeline(data) {
  // IMPORTANT: Strip `io` before any serialization — it is a Socket.IO object (not JSON-safe)
  const { io, ...serializableData } = data
  const ioRef = io || _io

  const jobId = `inline-${Date.now()}`
  console.log(`[QUEUE] Enqueuing inline pipeline for project: ${serializableData.projectId}, job: ${jobId}`)

  setImmediate(async () => {
    console.log(`[QUEUE] Starting inline pipeline job: ${jobId}`)
    try {
      await pipelineService.runPipeline({ ...serializableData, io: ioRef })
      console.log(`[QUEUE] Pipeline job ${jobId} completed successfully`)
    } catch (e) {
      console.error(`[QUEUE] Pipeline job ${jobId} FAILED: ${e.message}`)
      console.error(`[QUEUE] Stack: ${e.stack}`)
      logger.error('Inline pipeline error:', { message: e.message, stack: e.stack })
    }
  })

  return jobId
}

async function cancelPipeline(projectId) {
  // no-op in inline mode
}

module.exports = { initQueues, enqueuePipeline, cancelPipeline }
