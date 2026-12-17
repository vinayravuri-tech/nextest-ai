'use strict'
const express = require('express')
const Joi = require('joi')
const { authenticate } = require('../middleware/auth')
const { listProviders } = require('../integrations/registry')
const svc = require('../services/integrationService')

const router = express.Router()
router.use(authenticate)

const createSchema = Joi.object({
  kind: Joi.string().valid('test-management', 'repo').required(),
  provider: Joi.string().max(60).required(),
  name: Joi.string().trim().min(1).max(120).required(),
  config: Joi.object().pattern(Joi.string(), Joi.string().allow('').max(500)).default({}),
  secret: Joi.string().max(4000).allow('', null),
})

const fail = (res, e) => res.status(e.status && e.status < 600 ? (e.status === 401 || e.status === 403 ? 400 : e.status) : 500)
  .json({ success: false, error: e.message || 'Request failed' })

router.get('/providers', (req, res) => res.json({ success: true, providers: listProviders() }))

router.get('/', async (req, res) => {
  try { res.json({ success: true, integrations: await svc.list(req.user.id) }) } catch (e) { fail(res, e) }
})

router.post('/', async (req, res) => {
  const { error, value } = createSchema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })
  try { res.status(201).json({ success: true, integration: await svc.create(req.user.id, value) }) } catch (e) { fail(res, e) }
})

router.post('/:id/test', async (req, res) => {
  try {
    const { rows } = await require('../db/connection').query('SELECT kind FROM integrations WHERE id=$1 AND user_id=$2', [req.params.id, req.user.id])
    if (!rows[0]) return res.status(404).json({ success: false, error: 'Connection not found' })
    const client = await svc.getClient(req.user.id, req.params.id)
    const r = await client.test()
    res.json({ success: true, ok: Boolean(r.ok), message: r.message })
  } catch (e) { res.json({ success: true, ok: false, message: e.message }) }
})

router.delete('/:id', async (req, res) => {
  try {
    const ok = await svc.remove(req.user.id, req.params.id)
    if (!ok) return res.status(404).json({ success: false, error: 'Connection not found' })
    res.json({ success: true })
  } catch (e) { fail(res, e) }
})

module.exports = router
