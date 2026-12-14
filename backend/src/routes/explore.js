'use strict'
const express = require('express')
const Joi = require('joi')
const { authenticate } = require('../middleware/auth')
const explorerService = require('../services/explorerService')
const { generateScenarios, generateScripts } = require('../services/aiService')
const multer = require('multer')
const fs = require('fs/promises')

const router = express.Router()

const maybeAuthenticate = (req, res, next) => {
  const liteMode = String(process.env.NEXTEST_LITE_MODE || '').toLowerCase() === 'true'
  if (liteMode) return next()
  return authenticate(req, res, next)
}

const upload = multer({
  dest: '/tmp/nextest-uploads/',
  limits: { fileSize: 50 * 1024 * 1024 }, // 50MB per file
})

const schema = Joi.object({
  url: Joi.string().uri().required(),
  auth: Joi.object({
    loginUrl: Joi.string().uri().optional(),
    username: Joi.string().optional(),
    password: Joi.string().optional(),
    usernameSelector: Joi.string().optional(),
    passwordSelector: Joi.string().optional(),
    submitSelector: Joi.string().optional(),
  }).optional(),
})

const scriptSchema = Joi.object({
  url: Joi.string().uri().required(),
  auth: Joi.object({
    loginUrl: Joi.string().uri().optional(),
    username: Joi.string().optional(),
    password: Joi.string().optional(),
    usernameSelector: Joi.string().optional(),
    passwordSelector: Joi.string().optional(),
    submitSelector: Joi.string().optional(),
  }).optional(),
  framework: Joi.string().valid(
    'playwright',
    'python-playwright',
    'python-selenium',
    'java-selenium',
    'java-playwright'
  ).required(),
  requirement: Joi.string().optional(),
  scenarios: Joi.array().items(Joi.object()).optional(),
})

function _pickRepoPatterns(uploadedFiles = []) {
  // Heuristic: pull a few high-signal files to guide style (POM base tests, pages, utils, configs)
  const names = uploadedFiles
    .map(f => ({ f, n: String(f.originalname || '').toLowerCase() }))
    .filter(x => x.n)

  const scored = names.map(({ f, n }) => {
    let score = 0
    if (n.includes('basetest') || n.includes('base_test')) score += 5
    if (n.includes('page') || n.includes('pom')) score += 4
    if (n.includes('driver') || n.includes('factory') || n.includes('utils')) score += 3
    if (n.endsWith('.spec.ts') || n.endsWith('.spec.js') || n.includes('test')) score += 2
    if (n.endsWith('pom.xml') || n.endsWith('testng.xml')) score += 2
    if (n.endsWith('.java') || n.endsWith('.ts') || n.endsWith('.js') || n.endsWith('.py')) score += 1
    return { f, n, score }
  })

  scored.sort((a, b) => b.score - a.score)
  return scored.slice(0, 6).map(x => x.f)
}

async function _readUploadedTextFiles(files = []) {
  const supportedExts = ['.js', '.ts', '.jsx', '.tsx', '.py', '.java', '.xml', '.properties', '.yml', '.yaml', '.md', '.json']
  const out = []
  for (const f of files) {
    const name = String(f.originalname || '')
    const lower = name.toLowerCase()
    if (!supportedExts.some(ext => lower.endsWith(ext))) continue
    try {
      const content = await fs.readFile(f.path, 'utf-8')
      // keep it bounded; full context can be huge
      out.push({ path: name, content: content.slice(0, 20000) })
    } catch {
      // ignore unreadable
    }
  }
  return out
}

/**
 * POST /api/explore
 * Feature 1-4: Crawl website, extract UI map, locator intelligence, page detection.
 */
router.post('/explore', maybeAuthenticate, async (req, res) => {
  const { error, value } = schema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })

  const logs = []
  const exploration = await explorerService.explore(value.url, {
    log: (message, level = 'info') => logs.push({ message, level, timestamp: new Date().toISOString() }),
    auth: value.auth,
  })

  res.json({
    success: true,
    exploration,
    uiMap: exploration.uiMap,
    logs,
  })
})

/**
 * POST /api/explore/generate-scripts
 * Exclusive path: login (optional), explore, then generate scripts directly from
 * provided scenarios/steps + exploration context, without running the full pipeline.
 */
router.post('/explore/generate-scripts', maybeAuthenticate, async (req, res) => {
  const { error, value } = scriptSchema.validate(req.body)
  if (error) return res.status(400).json({ success: false, error: error.details[0].message })

  try {
    const logs = []
    const exploration = await explorerService.explore(value.url, {
      log: (message, level = 'info') => logs.push({ message, level, timestamp: new Date().toISOString() }),
      auth: value.auth,
    })

    const explorationResult = exploration || {}
    const codebaseContext = {
      uiMap: explorationResult.uiMap || {},
    }

    // Use provided scenarios if present; otherwise, generate scenarios from requirement + exploration
    const scenarios = Array.isArray(value.scenarios) && value.scenarios.length
      ? value.scenarios
      : await generateScenarios({
          explorationResult,
          userFlows: [],
          codebaseContext,
          requirement: value.requirement || 'Generate scenarios for the given steps and flow',
          framework: value.framework,
          projectId: null,
        })

    const { scripts } = await generateScripts({
      projectId: null,
      scenarios,
      framework: value.framework,
      codebaseContext,
      explorationResult,
    })

    return res.json({
      success: true,
      framework: value.framework,
      baseUrl: explorationResult.baseUrl || explorationResult.uiMap?.url || value.url,
      scenarios,
      scripts,
      logs,
    })
  } catch (err) {
    console.error('Error in /api/explore/generate-scripts:', err)
    return res.status(500).json({
      success: false,
      error: 'Failed to explore and generate scripts',
      details: err.message,
    })
  }
})

/**
 * POST /api/explore/generate-scripts-upload
 * Same as /explore/generate-scripts, but accepts uploaded repo files/folders as context (multipart/form-data).
 *
 * Form fields:
 *   - url (string, required)
 *   - framework (string, required)
 *   - requirement (string, optional)
 *   - auth (stringified JSON, optional)
 *   - scenarios (stringified JSON array, optional)
 * Files:
 *   - files[] (multiple)
 */
router.post('/explore/generate-scripts-upload', maybeAuthenticate, upload.array('files', 200), async (req, res) => {
  try {
    const url = String(req.body.url || '').trim()
    const framework = String(req.body.framework || '').trim()
    const requirement = String(req.body.requirement || '')

    if (!url) return res.status(400).json({ success: false, error: 'url is required' })
    if (!framework) return res.status(400).json({ success: false, error: 'framework is required' })

    let auth = undefined
    let scenarios = undefined
    try { auth = req.body.auth ? JSON.parse(req.body.auth) : undefined } catch { auth = undefined }
    try { scenarios = req.body.scenarios ? JSON.parse(req.body.scenarios) : undefined } catch { scenarios = undefined }

    const logs = []
    const exploration = await explorerService.explore(url, {
      log: (message, level = 'info') => logs.push({ message, level, timestamp: new Date().toISOString() }),
      auth,
    })

    const explorationResult = exploration || {}

    const picked = _pickRepoPatterns(req.files || [])
    const patternFiles = await _readUploadedTextFiles(picked)
    const allUploaded = await _readUploadedTextFiles((req.files || []).slice(0, 40))

    const codebaseContext = {
      uiMap: explorationResult.uiMap || {},
      test_patterns: patternFiles.map(p => `FILE: ${p.path}\n${p.content}`),
      repo_files: allUploaded.map(p => ({ path: p.path })),
    }

    const finalScenarios = Array.isArray(scenarios) && scenarios.length
      ? scenarios
      : await generateScenarios({
          explorationResult,
          userFlows: [],
          codebaseContext,
          requirement: requirement || 'Generate scenarios for the given steps and flow',
          framework,
          projectId: null,
        })

    const { scripts } = await generateScripts({
      projectId: null,
      scenarios: finalScenarios,
      framework,
      codebaseContext,
      explorationResult,
    })

    // cleanup temp uploads
    for (const f of req.files || []) {
      fs.rm(f.path, { force: true }).catch(() => null)
    }

    return res.json({
      success: true,
      framework,
      baseUrl: explorationResult.baseUrl || explorationResult.uiMap?.url || url,
      scenarios: finalScenarios,
      scripts,
      logs,
      context: {
        uploadedFileCount: (req.files || []).length,
        patternFileCount: patternFiles.length,
      },
    })
  } catch (err) {
    console.error('Error in /api/explore/generate-scripts-upload:', err)
    return res.status(500).json({
      success: false,
      error: 'Failed to explore and generate scripts (upload)',
      details: err.message,
    })
  }
})

module.exports = router

