'use strict'
const { exec } = require('child_process')
const { promisify } = require('util')
const path = require('path')
const fs = require('fs/promises')
const { query } = require('../db/connection')
const logger = require('../utils/logger')
const { XMLParser } = require('fast-xml-parser')

const execAsync = promisify(exec)

class ExecutorService {
  /**
   * Execute generated test scripts
   */
  async execute({ suiteId, projectId, framework, scripts, onTestDone, baseUrl }) {
    const uploadsRoot = path.join(__dirname, '../../uploads')
    const workDir = path.join(uploadsRoot, 'runs', String(suiteId), 'suite')
    const artifactsDir = path.join(workDir, 'artifacts')
    await fs.mkdir(workDir, { recursive: true })
    await fs.mkdir(artifactsDir, { recursive: true })

    try {
      // Write all script files
      for (const [filePath, content] of Object.entries(scripts)) {
        const fullPath = path.join(workDir, filePath)
        await fs.mkdir(path.dirname(fullPath), { recursive: true })
        await fs.writeFile(fullPath, content, 'utf8')
      }

      // Run based on framework
      let results
      switch (framework) {
        case 'playwright': results = await this.runPlaywright(workDir, suiteId, onTestDone); break
        case 'cypress': results = await this.runCypress(workDir, suiteId, onTestDone); break
        case 'python-playwright': results = await this.runPython(workDir, suiteId, onTestDone, { baseUrl, needsPlaywright: true }); break
        case 'python-selenium': results = await this.runPython(workDir, suiteId, onTestDone, { baseUrl, needsPlaywright: false }); break
        case 'java-selenium': results = await this.runJava(workDir, suiteId, onTestDone, { baseUrl }); break
        case 'java-playwright': results = await this.runJava(workDir, suiteId, onTestDone, { baseUrl }); break
        default: results = await this.runPlaywright(workDir, suiteId, onTestDone)
      }

      // Fallback: if runner produced no machine-readable results, mark pending cases as failed
      if (!results?.tests || results.tests.length === 0) {
        const { rows } = await query('SELECT id, name, type FROM test_cases WHERE suite_id = $1 ORDER BY created_at', [suiteId])
        results.tests = rows.map(r => ({
          id: r.id,
          name: `[caseId=${r.id}] ${r.name}`,
          status: 'fail',
          duration: 0,
          error: 'No test results were produced by the runner. Verify local toolchain (Node/Python/Java/Browser) and retry.',
          type: r.type || 'functional',
        }))
        results.summary = {
          total: results.tests.length,
          passed: 0,
          failed: results.tests.length,
          duration: 0,
        }
      }

      // Persist results to DB
      await this.persistResults(suiteId, results.tests)

      return results
    } catch (err) {
      const msg = err?.message ? String(err.message) : String(err || 'Unknown executor error')
      logger.error('ExecutorService.execute failed:', msg)

      const { rows } = await query('SELECT id, name, type FROM test_cases WHERE suite_id = $1 ORDER BY created_at', [suiteId]).catch(() => ({ rows: [] }))
      const tests = rows.map(r => ({
        id: r.id,
        name: `[caseId=${r.id}] ${r.name}`,
        status: 'fail',
        duration: 0,
        error: `Executor failed: ${msg}`,
        type: r.type || 'functional',
      }))

      if (tests.length) {
        await this.persistResults(suiteId, tests).catch(() => null)
      } else {
        await query(
          'UPDATE test_suites SET status = $1, duration_ms = $2 WHERE id = $3',
          ['failed', 0, suiteId]
        ).catch(() => null)
      }

      return {
        tests,
        summary: {
          total: tests.length,
          passed: 0,
          failed: tests.length,
          duration: 0,
        },
        error: msg,
      }
    }
  }

  async runPython(workDir, suiteId, onTestDone, opts) {
    const tests = []
    const start = Date.now()
    const env = {
      ...process.env,
      BASE_URL: opts?.baseUrl || process.env.BASE_URL,
      HEADLESS: (process.env.NEXTEST_HEADLESS || 'false').toLowerCase() === 'true' ? 'true' : (process.env.HEADLESS || 'false'),
      PYTHONDONTWRITEBYTECODE: '1',
    }
    try {
      // Create venv + install requirements
      const createVenvCmd = process.platform === 'win32'
        ? 'python -m venv venv && venv\\Scripts\\pip install -r requirements.txt'
        : 'python3 -m venv venv && venv/bin/pip install -r requirements.txt'
      await execAsync(createVenvCmd, { cwd: workDir, timeout: 8 * 60_000, env })

      // Playwright browsers for python-playwright
      if (opts?.needsPlaywright) {
        const installBrowsers = process.platform === 'win32'
          ? 'venv\\Scripts\\python -m playwright install chromium'
          : 'venv/bin/python -m playwright install chromium'
        await execAsync(installBrowsers, { cwd: workDir, timeout: 10 * 60_000, env }).catch(() => null)
      }

      // Run pytest with junit + html outputs under artifacts/
      const runCmd = process.platform === 'win32'
        ? 'venv\\Scripts\\pytest -v --junitxml=artifacts/junit.xml --html=artifacts/report.html --self-contained-html'
        : 'venv/bin/pytest -v --junitxml=artifacts/junit.xml --html=artifacts/report.html --self-contained-html'
      await execAsync(runCmd, { cwd: workDir, timeout: 15 * 60_000, env })
    } catch (err) {
      // pytest exits non-zero on failures; still parse reports
      logger.warn('Python execution finished with errors (will parse junit):', err.message)
    }

    // Parse JUnit XML for pass/fail + errors
    const junitPath = path.join(workDir, 'artifacts', 'junit.xml')
    const junit = await fs.readFile(junitPath, 'utf8').catch(() => '')
    const parsed = this.parseJUnitXml(junit)
    for (const t of parsed.tests) {
      await onTestDone(t)
      tests.push(t)
    }

    return {
      tests,
      summary: {
        total: tests.length,
        passed: tests.filter(t => t.status === 'pass').length,
        failed: tests.filter(t => t.status === 'fail').length,
        duration: Date.now() - start,
      },
    }
  }

  async runJava(workDir, suiteId, onTestDone, opts) {
    const tests = []
    const start = Date.now()
    const env = {
      ...process.env,
      baseUrl: opts?.baseUrl || process.env.baseUrl,
      headless: (process.env.NEXTEST_HEADLESS || 'false').toLowerCase() === 'true' ? 'true' : (process.env.headless || 'false'),
    }
    try {
      // Run maven test
      await execAsync('mvn test', { cwd: workDir, timeout: 20 * 60_000, env })
    } catch (err) {
      logger.warn('Maven execution finished with errors (will parse surefire):', err.message)
    }

    // Parse Surefire XML if present
    const surefireDir = path.join(workDir, 'target', 'surefire-reports')
    const files = await fs.readdir(surefireDir).catch(() => [])
    const xmlFiles = files.filter(f => f.endsWith('.xml'))
    for (const f of xmlFiles) {
      const xml = await fs.readFile(path.join(surefireDir, f), 'utf8').catch(() => '')
      const parsed = this.parseJUnitXml(xml)
      for (const t of parsed.tests) {
        await onTestDone(t)
        tests.push(t)
      }
    }

    return {
      tests,
      summary: { total: tests.length, passed: tests.filter(t => t.status === 'pass').length, failed: tests.filter(t => t.status === 'fail').length, duration: Date.now() - start },
    }
  }

  async runPlaywright(workDir, suiteId, onTestDone) {
    const env = {
      ...process.env,
      HEADLESS: (process.env.NEXTEST_HEADLESS || 'false').toLowerCase() === 'true' ? 'true' : (process.env.HEADLESS || 'false'),
    }
    // Install deps
    try {
      await execAsync('npm install --prefer-offline', { cwd: workDir, timeout: 10 * 60_000, env })
      await execAsync('npx playwright install chromium', { cwd: workDir, timeout: 15 * 60_000, env }).catch(() => null)
    } catch { /* continue */ }

    const tests = []
    const start = Date.now()

    // Try to run actual Playwright with self-healing
    try {
      await execAsync('npx playwright test', { cwd: workDir, timeout: 15 * 60_000, env })
    } catch {
      // Non-zero exit is expected when some tests fail; continue to parse results
    }

    // Parse json report if configured by generated suite
    const jsonPath = path.join(workDir, 'artifacts', 'results.json')
    const raw = await fs.readFile(jsonPath, 'utf8').catch(() => '')
    const parsed = this.parsePlaywrightJson(raw)
    for (const t of parsed.tests) {
      if (t.screenshotPath && path.isAbsolute(t.screenshotPath)) {
        t.screenshotPath = path.relative(workDir, t.screenshotPath)
      }
      await onTestDone(t)
      tests.push(t)
    }

    const total = tests.length
    const passed = tests.filter(t => t.status === 'pass').length
    const failed = tests.filter(t => t.status === 'fail').length

    return {
      tests,
      summary: { total, passed, failed, duration: Date.now() - start },
    }
  }

  async runCypress(workDir, suiteId, onTestDone) {
    // Stub for Cypress execution — same pattern as Playwright
    return this.runPlaywright(workDir, suiteId, onTestDone)
  }

  parsePlaywrightJson(output) {
    try {
      const data = JSON.parse(output)
      const out = []

      const walkSuites = (suites) => {
        for (const s of suites || []) {
          for (const spec of s.specs || []) {
            const test = spec.tests?.[0]
            const last = test?.results?.[test.results.length - 1]
            const title = spec.title || test?.title || 'Test'
            const caseId = this.extractCaseId(title)
            const attachments = (last?.attachments || []).map(a => a.path).filter(Boolean)
            const statusRaw = String(last?.status || '').toLowerCase()
            const ok = statusRaw === 'passed'
            out.push({
              id: caseId || null,
              name: title,
              status: ok ? 'pass' : 'fail',
              duration: last?.duration || 0,
              error: last?.error?.message || null,
              type: 'functional',
              screenshotPath: attachments.find(p => String(p).endsWith('.png')) || null,
            })
          }
          walkSuites(s.suites)
        }
      }
      walkSuites(data.suites)
      return { tests: out }
    } catch {
      return { tests: [] }
    }
  }

  extractCaseId(name) {
    if (!name) return null
    const m = String(name).match(/\[caseId=([0-9a-fA-F-]{36})\]/)
    return m ? m[1] : null
  }

  parseJUnitXml(xml) {
    if (!xml) return { tests: [] }
    try {
      const parser = new XMLParser({ ignoreAttributes: false, attributeNamePrefix: '' })
      const doc = parser.parse(xml)
      const suites = doc.testsuite ? [doc.testsuite] : (doc.testsuites?.testsuite ? (Array.isArray(doc.testsuites.testsuite) ? doc.testsuites.testsuite : [doc.testsuites.testsuite]) : [])
      const tests = []
      const allCases = []
      for (const s of suites) {
        const tcs = s.testcase ? (Array.isArray(s.testcase) ? s.testcase : [s.testcase]) : []
        allCases.push(...tcs)
      }
      for (const tc of allCases) {
        const name = tc.name || 'test'
        const caseId = this.extractCaseId(name) || (String(name).match(/caseId=([0-9a-fA-F-]{36})/) || [])[1] || null
        const failed = Boolean(tc.failure || tc.error)
        const msg = tc.failure?.message || tc.error?.message || null
        const text = tc.failure?.['#text'] || tc.error?.['#text'] || null
        tests.push({
          id: caseId,
          name,
          status: failed ? 'fail' : 'pass',
          duration: tc.time ? Math.round(parseFloat(tc.time) * 1000) : 0,
          error: text || msg || null,
          type: 'functional',
        })
      }
      return { tests }
    } catch {
      return { tests: [] }
    }
  }

  async persistResults(suiteId, tests) {
    const suiteBaseUrl = `/uploads/runs/${String(suiteId)}/suite`
    const screenshotDir = path.join(__dirname, '../../uploads', 'runs', String(suiteId), 'suite', 'artifacts', 'screenshots')
    const screenshotFiles = await fs.readdir(screenshotDir).catch(() => [])

    for (const t of tests) {
      const status = t.status === 'pass' ? 'pass' : 'fail'
      const duration = Number.isFinite(t.duration) ? Math.round(t.duration) : 0
      const error = t.error || null
      let screenshot = null

      if (t.screenshotPath) {
        const rel = String(t.screenshotPath).replace(/\\/g, '/').replace(/^\.\//, '')
        screenshot = `${suiteBaseUrl}/${rel}`
      } else if (status === 'fail') {
        const byCase = t.id ? screenshotFiles.find(f => f.includes(String(t.id))) : null
        const anyPng = byCase || screenshotFiles.find(f => f.toLowerCase().endsWith('.png'))
        if (anyPng) screenshot = `${suiteBaseUrl}/artifacts/screenshots/${anyPng}`
      }

      if (t.id) {
        await query(
          `UPDATE test_cases SET status = $1, duration_ms = $2, error_msg = $3, screenshot = $4
           WHERE id = $5 AND suite_id = $6`,
          [status, duration, error, screenshot, t.id, suiteId]
        )
      } else {
        await query(
          `UPDATE test_cases SET status = $1, duration_ms = $2, error_msg = $3, screenshot = $4
           WHERE suite_id = $5 AND name = $6`,
          [status, duration, error, screenshot, suiteId, t.name]
        ).catch(() => null)
      }
    }

    await query(
      `UPDATE test_suites SET status = $1, duration_ms = $2 WHERE id = $3`,
      [
        tests.some(t => t.status !== 'pass') ? 'failed' : 'completed',
        tests.reduce((s, t) => s + (Number.isFinite(t.duration) ? t.duration : 0), 0),
        suiteId
      ]
    )
  }
}

module.exports = new ExecutorService()
