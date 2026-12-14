'use strict'
const express  = require('express')
const router   = express.Router()
const bcrypt   = require('bcryptjs')
const jwt      = require('jsonwebtoken')
const Joi      = require('joi')
const { query } = require('../db/connection')
const { authenticate } = require('../middleware/auth')

const JWT_SECRET  = process.env.JWT_SECRET || 'nextest-dev-secret'
const JWT_EXPIRES = process.env.JWT_EXPIRES_IN || '7d'

const registerSchema = Joi.object({
  name:     Joi.string().min(2).max(100).required(),
  email:    Joi.string().email().required(),
  password: Joi.string().min(8).required(),
})

const loginSchema = Joi.object({
  email:    Joi.string().email().required(),
  password: Joi.string().required(),
})

// POST /api/auth/register
router.post('/register', async (req, res) => {
  const { error, value } = registerSchema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })

  const { rows: existing } = await query('SELECT id FROM users WHERE email = $1', [value.email])
  if (existing.length) return res.status(409).json({ success: false, error: 'Email already registered' })

  const hash = await bcrypt.hash(value.password, 12)
  const { rows: [user] } = await query(
    'INSERT INTO users (name, email, password) VALUES ($1, $2, $3) RETURNING id, name, email, role',
    [value.name, value.email, hash]
  )

  const token = jwt.sign({ id: user.id, email: user.email, role: user.role }, JWT_SECRET, { expiresIn: JWT_EXPIRES })
  res.status(201).json({ success: true, user, token })
})

// POST /api/auth/login
router.post('/login', async (req, res) => {
  const { error, value } = loginSchema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })

  const { rows } = await query('SELECT * FROM users WHERE email = $1', [value.email])
  if (!rows.length) return res.status(401).json({ success: false, error: 'Invalid credentials' })

  const user = rows[0]
  const valid = await bcrypt.compare(value.password, user.password)
  if (!valid) return res.status(401).json({ success: false, error: 'Invalid credentials' })

  const token = jwt.sign({ id: user.id, email: user.email, role: user.role }, JWT_SECRET, { expiresIn: JWT_EXPIRES })
  res.json({ success: true, user: { id: user.id, name: user.name, email: user.email, role: user.role }, token })
})

// GET /api/auth/me
router.get('/me', authenticate, async (req, res) => {
  const { rows } = await query('SELECT id, name, email, role, created_at FROM users WHERE id = $1', [req.user.id])
  if (!rows.length) return res.status(404).json({ success: false, error: 'User not found' })
  res.json({ success: true, user: rows[0] })
})

// POST /api/auth/logout
router.post('/logout', authenticate, (req, res) => {
  res.json({ success: true })
})

module.exports = router
