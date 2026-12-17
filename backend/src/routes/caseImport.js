'use strict'
const express = require('express')
const Joi = require('joi')
const { authenticate } = require('../middleware/auth')
const svc = require('../services/integrationService')
const { getProvider } = require('../integrations/registry')
const { learnConventions, toPublic } = require('../services/conventionService')
const { generate } = require('../services/caseScriptService')
const { normalizeCase } = require('../integrations/caseModel')
const db = require('../db/connection')

const router = express.Router()
router.use(authenticate)

const MAX = 50
const idStr = Joi.alternatives(Joi.string().max(64), Joi.number()).custom(v => String(v).trim())
const caseSchema = Joi.object({
  id: idStr.required(), title: Joi.string().allow('').max(500), priority: Joi.any(), module: Joi.any(),
  description: Joi.string().allow('').max(20000), url: Joi.string().allow('').max(1000),
  steps: Joi.array().items(Joi.object({ n: Joi.number(), action: Joi.string().allow('').max(5000), expected: Joi.string().allow('').max(5000) })).max(200).default([]),
}).unknown(false)
const branchStr = Joi.string().max(200).pattern(/^[\w./-]+$/)

const fetchSchema = Joi.object({
  connectionId: Joi.string().uuid(), provider: Joi.string().valid('manual'),
  ids: Joi.array().items(idStr).min(1).max(MAX), manualCases: Joi.array().max(200),
}).or('connectionId', 'provider')
const convSchema = Joi.object({ repoConnectionId: Joi.string().uuid().required(), branch: branchStr })
const genSchema = convSchema.keys({ cases: Joi.array().items(caseSchema).min(1).max(MAX).required(), conventions: Joi.any() })
const prSchema = Joi.object({
  repoConnectionId: Joi.string().uuid().required(), baseBranch: branchStr, branchName: branchStr,
  title: Joi.string().trim().min(1).max(250).required(), description: Joi.string().allow('').max(20000),
  draft: Joi.boolean().default(true),
  files: Joi.array().items(Joi.object({ path: Joi.string().max(500).required(), content: Joi.string().allow('').max(500000).required() })).min(1).max(MAX).required(),
  confirm: Joi.boolean().valid(true).required(),
})

const validate = (schema) => (req, res, next) => {
  const { error, value } = schema.validate(req.body, { stripUnknown: false })
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })
  req.body = value
  next()
}
const fail = (res, e) => {
  const status = e.status === 401 || e.status === 403 ? 400 : (e.status >= 400 && e.status < 600 ? e.status : 500)
  res.status(status).json({ success: false, error: e.message || 'Request failed' })
}
const safePath = (p) => !/(^|[\\/])\.\.([\\/]|$)/.test(p) && !/^([\\/]|[A-Za-z]:)/.test(p) && !/(^|\/)\.git(\/|$)/.test(p)

router.post('/fetch', validate(fetchSchema), async (req, res) => {
  const { connectionId, provider, ids, manualCases } = req.body
  try {
    if (provider === 'manual') {
      return res.json({ success: true, cases: getProvider('test-management', 'manual').parseManual(manualCases), errors: [] })
    }
    if (!ids) return res.status(400).json({ success: false, error: 'ids are required' })
    const client = await svc.getClient(req.user.id, connectionId, 'test-management')
    const cases = [], errors = []
    for (const id of [...new Set(ids)]) {
      try { cases.push(await client.fetchCase(id)) } catch (e) { errors.push({ id, error: e.message }) }
    }
    res.json({ success: true, cases, errors })
  } catch (e) { fail(res, e) }
})

router.post('/conventions', validate(convSchema), async (req, res) => {
  try {
    const repo = await svc.getClient(req.user.id, req.body.repoConnectionId, 'repo')
    res.json({ success: true, conventions: toPublic(await learnConventions(repo, { branch: req.body.branch })) })
  } catch (e) { fail(res, e) }
})

router.post('/generate', validate(genSchema), async (req, res) => {
  try {
    const repo = await svc.getClient(req.user.id, req.body.repoConnectionId, 'repo')
    // Always re-learn server side: sample contents never travel through the browser.
    const conv = await learnConventions(repo, { branch: req.body.branch })
    const files = await generate(req.body.cases.map(normalizeCase), conv, repo)
    res.json({ success: true, conventions: toPublic(conv), files })
  } catch (e) { fail(res, e) }
})

router.post('/pull-request', validate(prSchema), async (req, res) => {
  const b = req.body
  const bad = b.files.find(f => !safePath(f.path))
  if (bad) return res.status(400).json({ success: false, error: `Unsafe file path: ${bad.path}` })
  try {
    const repo = await svc.getClient(req.user.id, b.repoConnectionId, 'repo')
    const base = b.baseBranch || await repo.defaultBranch()
    const branch = b.branchName || `nextest-ai/cases-${new Date().toISOString().replace(/[-:T]/g, '').slice(0, 12)}`
    await repo.createBranch(branch, base)
    await repo.pushFiles({ branch, baseBranch: base, files: b.files, message: b.title })
    const pr = await repo.createPullRequest({ sourceBranch: branch, targetBranch: base, title: b.title, description: b.description || '', draft: b.draft })
    res.json({ success: true, pullRequest: { id: pr.id, url: pr.url, branch, baseBranch: base, draft: pr.draft } })
  } catch (e) { fail(res, e) }
})

module.exports = router
