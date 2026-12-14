'use strict'
const logger = require('../utils/logger')

function registerSocketHandlers(io) {
  io.on('connection', (socket) => {
    logger.info(`Socket connected: ${socket.id}`)

    socket.on('join:project', (projectId) => {
      socket.join(`project:${projectId}`)
      logger.info(`Socket ${socket.id} joined project room: ${projectId}`)
    })

    socket.on('leave:project', (projectId) => {
      socket.leave(`project:${projectId}`)
    })

    socket.on('disconnect', () => {
      logger.info(`Socket disconnected: ${socket.id}`)
    })
  })
}

module.exports = { registerSocketHandlers }
