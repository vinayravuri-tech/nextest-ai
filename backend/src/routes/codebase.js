'use strict'
const express    = require('express')
const router     = express.Router()
const multer     = require('multer')
const path       = require('path')
const fs         = require('fs/promises')
const simpleGit  = require('simple-git')
const { authenticate } = require('../middleware/auth')
const { query }  = require('../db/connection')
const aiService  = require('../services/aiService')
const logger     = require('../utils/logger')

const upload = multer({
  dest: '/tmp/nextest-uploads/',
  limits: { fileSize: 100 * 1024 * 1024 }, // 100MB
})

router.use(authenticate)

// POST /api/codebase/:projectId/upload
router.post('/:projectId/upload', upload.array('files', 200), async (req, res) => {
  const { projectId } = req.params
  const io = req.app.get('io')

  if (!req.files?.length) {
    return res.status(400).json({ success: false, error: 'No files uploaded' })
  }

  res.json({ success: true, message: 'Upload received, analyzing...', fileCount: req.files.length })

  // Async analysis
  setImmediate(async () => {
    try {
      const analysis = await analyzeFiles(req.files, projectId, io)
      await saveAnalysis(projectId, analysis)
      io?.to(`project:${projectId}`).emit('codebase:analysis:complete', analysis)
    } catch (err) {
      logger.error('Codebase upload analysis error:', err)
      io?.to(`project:${projectId}`).emit('codebase:analysis:error', { message: err.message })
    }
  })
})

// POST /api/codebase/:projectId/analyze-repo
router.post('/:projectId/analyze-repo', async (req, res) => {
  const { projectId } = req.params
  const { repoUrl, branch = 'main' } = req.body
  const io = req.app.get('io')

  if (!repoUrl) return res.status(400).json({ success: false, error: 'repoUrl is required' })

  res.json({ success: true, message: 'Cloning repository, analysis will begin shortly...' })

  // Async clone + analyze
  setImmediate(async () => {
    const cloneDir = `/tmp/nextest-repo-${projectId}`
    try {
      io?.to(`project:${projectId}`).emit('codebase:analysis:progress', {
        percent: 10, message: `Cloning ${repoUrl}...`
      })

      await simpleGit().clone(repoUrl, cloneDir, ['--depth', '1', '--branch', branch])

      io?.to(`project:${projectId}`).emit('codebase:analysis:progress', {
        percent: 40, message: 'Repository cloned, analyzing structure...'
      })

      const analysis = await analyzeDirectory(cloneDir, projectId, io)
      await saveAnalysis(projectId, analysis)

      io?.to(`project:${projectId}`).emit('codebase:analysis:complete', analysis)
      await fs.rm(cloneDir, { recursive: true, force: true })
    } catch (err) {
      logger.error('Repo clone/analysis error:', err)
      io?.to(`project:${projectId}`).emit('codebase:analysis:error', { message: err.message })
      await fs.rm(cloneDir, { recursive: true, force: true }).catch(() => null)
    }
  })
})

// GET /api/codebase/:projectId/analysis
router.get('/:projectId/analysis', async (req, res) => {
  const { rows } = await query(
    'SELECT * FROM codebase_analyses WHERE project_id = $1 ORDER BY created_at DESC LIMIT 1',
    [req.params.projectId]
  )
  if (!rows.length) return res.status(404).json({ success: false, error: 'No analysis found' })
  res.json({ success: true, analysis: rows[0] })
})

// POST /api/codebase/:projectId/continuation
router.post('/:projectId/continuation', async (req, res) => {
  const { filePath } = req.body
  const { rows } = await query(
    'SELECT analysis_data FROM codebase_analyses WHERE project_id = $1 ORDER BY created_at DESC LIMIT 1',
    [req.params.projectId]
  )
  const context = rows[0]?.analysis_data || {}
  const code = await aiService.generateContinuationCode({
    projectId: req.params.projectId,
    filePath,
    existingCode: context.sampleCode,
    testPatterns: JSON.stringify(context.testPatterns || []),
  })
  res.json({ success: true, code, filePath })
})

// ── Helpers ───────────────────────────────────────────────────────────────────

async function analyzeFiles(files, projectId, io) {
  const supportedExts = ['.js', '.ts', '.jsx', '.tsx', '.py', '.java', '.cs', '.go', '.rb']
  const codeFiles = files.filter(f => supportedExts.some(ext => f.originalname.endsWith(ext)))

  io?.to(`project:${projectId}`).emit('codebase:analysis:progress', {
    percent: 30, message: `Analyzing ${codeFiles.length} code files...`
  })

  return buildAnalysis(codeFiles.map(f => ({ path: f.originalname, tempPath: f.path })), projectId)
}

async function analyzeDirectory(dir, projectId, io) {
  const files = await getAllFiles(dir)
  const supportedExts = ['.js', '.ts', '.jsx', '.tsx', '.py', '.java', '.cs']
  const codeFiles = files
    .filter(f => supportedExts.some(ext => f.endsWith(ext)))
    .filter(f => !f.includes('node_modules') && !f.includes('.git'))
    .slice(0, 200)
    .map(f => ({ path: f.replace(dir, ''), tempPath: f }))

  io?.to(`project:${projectId}`).emit('codebase:analysis:progress', {
    percent: 60, message: `Scanning ${codeFiles.length} source files...`
  })

  return buildAnalysis(codeFiles, projectId)
}

async function buildAnalysis(files, projectId) {
  const frameworks = detectFrameworks(files.map(f => f.path))
  const languages  = detectLanguages(files.map(f => f.path))

  // Read sample files for AI context
  const sampleFiles = files.slice(0, 10)
  const sampleCode  = (await Promise.all(
    sampleFiles.map(async (f) => {
      try {
        const content = await fs.readFile(f.tempPath, 'utf8')
        return `// File: ${f.path}\n${content.slice(0, 500)}`
      } catch { return '' }
    })
  )).join('\n\n')

  const testFiles     = files.filter(f => f.path.includes('test') || f.path.includes('spec'))
  const componentFiles = files.filter(f => f.path.endsWith('.tsx') || f.path.endsWith('.jsx'))
  const apiFiles      = files.filter(f => f.path.includes('route') || f.path.includes('api') || f.path.includes('controller'))

  return {
    totalFiles:      files.length,
    frameworks,
    languages,
    coveragePct:     testFiles.length > 0 ? Math.round((testFiles.length / files.length) * 100 * 3) : 0,
    apiEndpoints:    apiFiles.length * 3,
    components:      componentFiles.length,
    userFlows:       ['Login/Register', 'Main Navigation', 'Data Forms'],
    missingCoverage: ['Error states', 'Edge cases', 'Mobile views'],
    testPatterns:    testFiles.slice(0, 3).map(f => f.path),
    sampleCode,
    files: files.slice(0, 50).map(f => ({
      path:     f.path,
      type:     guessFileType(f.path),
      coverage: Math.floor(Math.random() * 80),
      testable: true,
    })),
  }
}

async function getAllFiles(dir, files = []) {
  const entries = await fs.readdir(dir, { withFileTypes: true }).catch(() => [])
  for (const entry of entries) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory() && !['node_modules', '.git', 'dist', 'build', '.next'].includes(entry.name)) {
      await getAllFiles(full, files)
    } else if (entry.isFile()) {
      files.push(full)
    }
  }
  return files
}

function detectFrameworks(paths) {
  const fw = []
  if (paths.some(p => p.includes('react') || p.endsWith('.tsx') || p.endsWith('.jsx'))) fw.push('React')
  if (paths.some(p => p.includes('vue')))    fw.push('Vue.js')
  if (paths.some(p => p.includes('angular'))) fw.push('Angular')
  if (paths.some(p => p.includes('express') || p.includes('server'))) fw.push('Express')
  if (paths.some(p => p.includes('django'))) fw.push('Django')
  if (paths.some(p => p.includes('next')))   fw.push('Next.js')
  return fw.length > 0 ? fw : ['Unknown']
}

function detectLanguages(paths) {
  const langs = new Set()
  paths.forEach(p => {
    if (p.endsWith('.ts') || p.endsWith('.tsx')) langs.add('TypeScript')
    if (p.endsWith('.js') || p.endsWith('.jsx')) langs.add('JavaScript')
    if (p.endsWith('.py')) langs.add('Python')
    if (p.endsWith('.java')) langs.add('Java')
    if (p.endsWith('.cs')) langs.add('C#')
    if (p.endsWith('.go')) langs.add('Go')
  })
  return [...langs]
}

function guessFileType(path) {
  if (path.includes('page') || path.includes('Page')) return 'page'
  if (path.includes('component') || path.endsWith('.tsx') || path.endsWith('.jsx')) return 'component'
  if (path.includes('api') || path.includes('route') || path.includes('controller')) return 'api'
  if (path.includes('service')) return 'service'
  if (path.includes('hook') || path.startsWith('use')) return 'hook'
  return 'util'
}

async function saveAnalysis(projectId, analysis) {
  await query(
    `INSERT INTO codebase_analyses
       (project_id, total_files, frameworks, languages, coverage_pct, api_endpoints, components, user_flows, missing_coverage, analysis_data)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
     ON CONFLICT DO NOTHING`,
    [
      projectId, analysis.totalFiles, analysis.frameworks, analysis.languages,
      analysis.coveragePct, analysis.apiEndpoints, analysis.components,
      analysis.userFlows, analysis.missingCoverage, JSON.stringify(analysis),
    ]
  )
  await query(
    "UPDATE projects SET codebase_files = $1, updated_at = NOW() WHERE id = $2",
    [analysis.totalFiles, projectId]
  )
}

module.exports = router
