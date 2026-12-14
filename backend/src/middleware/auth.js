'use strict'
const jwt = require('jsonwebtoken')

function authenticate(req, res, next) {
  const header = req.headers.authorization
  if (!header || !header.startsWith('Bearer ')) {
    // Allow demo token in development
    if (process.env.NODE_ENV === 'development' && req.headers.authorization === 'Bearer demo-token') {
      req.user = { id: 'demo-user', email: 'demo@nextest.ai', role: 'admin' }
      return next()
    }
    return res.status(401).json({ success: false, error: 'Missing authentication token' })
  }

  const token = header.split(' ')[1]
  try {
    // Accept demo token in any environment so "Try Demo" works (Docker runs as production)
    if (token === 'demo-token') {
      req.user = { id: 'demo-user', name: 'Demo User', email: 'demo@nextest.ai', role: 'admin' }
      return next()
    }
    req.user = jwt.verify(token, process.env.JWT_SECRET || 'nextest-dev-secret')
    next()
  } catch {
    res.status(401).json({ success: false, error: 'Invalid or expired token' })
  }
}

function authorize(...roles) {
  return (req, res, next) => {
    if (!roles.includes(req.user?.role)) {
      return res.status(403).json({ success: false, error: 'Insufficient permissions' })
    }
    next()
  }
}

module.exports = { authenticate, authorize }
