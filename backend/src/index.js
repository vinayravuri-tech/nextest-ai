'use strict'
require('dotenv').config()
require('express-async-errors')

// ── Global crash handlers (catches async setImmediate pipeline failures) ──────
process.on('unhandledRejection', (reason, promise) => {
  const logger = require('./utils/logger')
  logger.error('UNHANDLED REJECTION in background job:', {
    reason: reason instanceof Error ? reason.message : String(reason),
    stack: reason instanceof Error ? reason.stack : undefined,
    promise: String(promise),
  })
})
process.on('uncaughtException', (err) => {
  const logger = require('./utils/logger')
  logger.error('UNCAUGHT EXCEPTION:', { message: err.message, stack: err.stack })
})

const express = require('express')
const http = require('http')
const cors = require('cors')
const helmet = require('helmet')
const morgan = require('morgan')
const compression = require('compression')
const { Server } = require('socket.io')
const path = require('path')

const logger = require('./utils/logger')
const { initDb } = require('./db/connection')
const { initRedis } = require('./db/redis')
const { initQueues } = require('./services/queueService')
const { registerSocketHandlers } = require('./services/socketService')

// ── Routes ────────────────────────────────────────────────────────────────────
const authRoutes = require('./routes/auth')
const projectRoutes = require('./routes/projects')
const pipelineRoutes = require('./routes/pipeline')
const codebaseRoutes = require('./routes/codebase')
const suitesRoutes = require('./routes/suites')
const reportsRoutes = require('./routes/reportsRouter')
const healthRoutes = require('./routes/health')
const healRoutes = require('./routes/heal')
const enhancedAIRoutes = require('./routes/enhancedAI')  // ← NEW: Visual regression, requirement analysis
const exploreRoutes = require('./routes/explore')
const aiRoutes = require('./routes/ai')
const integrationRoutes = require('./routes/integrations')
const caseImportRoutes = require('./routes/caseImport')

const app = express()
const server = http.createServer(app)

// ── Socket.IO ─────────────────────────────────────────────────────────────────
const io = new Server(server, {
  cors: { origin: process.env.FRONTEND_URL || 'http://localhost:5173', credentials: true },
  transports: ['websocket', 'polling'],
})
app.set('io', io)

// ── Middleware ────────────────────────────────────────────────────────────────
app.use(helmet({ contentSecurityPolicy: false }))
app.use(cors({ origin: process.env.FRONTEND_URL || 'http://localhost:5173', credentials: true }))
app.use(compression())
app.use(morgan('combined', { stream: { write: msg => logger.info(msg.trim()) } }))
app.use(express.json({ limit: '50mb' }))
app.use(express.urlencoded({ extended: true, limit: '50mb' }))
app.use('/uploads', express.static(path.join(__dirname, '../uploads')))

// ── API Routes ────────────────────────────────────────────────────────────────
app.use('/api/health', healthRoutes)
app.use('/api/auth', authRoutes)
app.use('/api/projects', projectRoutes)
app.use('/api/pipeline', pipelineRoutes)
app.use('/api/codebase', codebaseRoutes)
app.use('/api/suites', suitesRoutes)
app.use('/api/reports', reportsRoutes)
app.use('/api/heal', healRoutes)
app.use('/api/integrations', integrationRoutes)
app.use('/api/case-import', caseImportRoutes)
app.use('/api', enhancedAIRoutes)              // ← NEW: Enhanced AI features
app.use('/api', exploreRoutes)
app.use('/api', aiRoutes)

// ── Global Error Handler ──────────────────────────────────────────────────────
app.use((err, req, res, next) => {
  logger.error(`${err.status || 500} — ${err.message}`, { stack: err.stack })
  res.status(err.status || 500).json({
    success: false,
    error: err.message || 'Internal server error',
    ...(process.env.NODE_ENV === 'development' && { stack: err.stack }),
  })
})
app.use((req, res) => res.status(404).json({ success: false, error: `Route not found: ${req.originalUrl}` }))

// ── Bootstrap ─────────────────────────────────────────────────────────────────
async function bootstrap() {
  try {
    const liteMode = String(process.env.NEXTEST_LITE_MODE || '').toLowerCase() === 'true'
    if (!liteMode) {
      await initDb()
      logger.info('✅ Database connected')
      await initRedis()
      logger.info('✅ Redis connected')
      await initQueues(io)
      logger.info('✅ Job queues initialized')
      registerSocketHandlers(io)
      logger.info('✅ Socket.IO handlers registered')
    } else {
      logger.warn('⚠ NEXTEST_LITE_MODE=true — starting API without DB/Redis/queues (Explore/Generate only)')
    }

    const PORT = process.env.PORT || 3001
    server.listen(PORT, () => logger.info(`🚀 NEXTEST API running on http://localhost:${PORT}`))
  } catch (err) {
    logger.error('Failed to start server:', err)
    process.exit(1)
  }
}

bootstrap()
module.exports = { app, server, io }
