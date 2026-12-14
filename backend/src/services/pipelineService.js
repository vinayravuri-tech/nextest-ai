'use strict'
/**
 * NEXTEST Pipeline Service — Multi-Phase Agent Orchestration
 * ===========================================================
 * Upgraded with PentAGI-inspired patterns:
 *  - Each phase delegates to a specialized agent (via aiService)
 *  - Agent tasks tracked in DB (agent_tasks table)
 *  - Real-time events emitted via Socket.IO per agent action
 *  - Memory recalled at start, stored at end
 *  - Graceful fallback: non-critical phase failures don't abort the run
 */
const { query } = require('../db/connection')
const logger = require('../utils/logger')
const explorerService = require('./explorerService')
const aiService = require('./aiService')
const executorService = require('./executorService')
const reportService = require('./reportService')

// Pipeline phase definitions — maps each phase to its specialist agent
const PIPELINE_PHASES = [
  { id: 0, name: 'explore', agent: 'explorer', critical: true },
  { id: 1, name: 'understand', agent: 'analyst', critical: false },
  { id: 2, name: 'codebase', agent: 'analyst', critical: false },
  { id: 3, name: 'generate', agent: 'generator', critical: true },
  { id: 4, name: 'script', agent: 'generator', critical: true },
  { id: 5, name: 'execute', agent: 'executor', critical: false },
  { id: 6, name: 'report', agent: 'orchestrator', critical: false },
]

class PipelineService {
  async runPipeline({ projectId, userId, targetUrl, framework, requirement, analyzeCodebase, io }) {
    console.log(`[PIPELINE SERVICE] Starting runPipeline for Project: ${projectId} on URL: ${targetUrl}`);
    const emit = (event, data) => io?.to(`project:${projectId}`).emit(event, data)

    // Emit with agent context — frontend can show which agent is active
    const log = async (phase, message, level = 'info', agentType = null) => {
      const agent = agentType || PIPELINE_PHASES.find(p => p.name === phase)?.agent || 'orchestrator'
      console.log(`[PIPELINE LOG] Phase: ${phase} | Agent: ${agent} | Level: ${level} | Msg: ${message}`);
      emit('pipeline:log', { phase, message, level, agent, timestamp: new Date().toISOString() })
      emit('pipeline:agent', { agent, status: level === 'success' ? 'done' : 'running', phase })
      try {
        await query(
          'INSERT INTO pipeline_logs (project_id, phase, message, level) VALUES ($1, $2, $3, $4)',
          [projectId, phase, message, level]
        )
      } catch { /* non-fatal */ }
    }

    try {
      try {
        // ── RECALL PAST MEMORY before starting ──────────────────────────────────
        const pastPatterns = await aiService.recallMemories(projectId, 'pattern', 3)
        if (pastPatterns.length) {
          emit('pipeline:memory', { count: pastPatterns.length, type: 'patterns' })
          logger.info(`Recalled ${pastPatterns.length} past memories for project ${projectId}`)
        }
      } catch (memErr) {
        logger.warn('recallMemories failed (non-fatal):', memErr.message)
      }

      // ── PHASE 1: EXPLORE ─────────────────────────────────────────────────────
      emit('pipeline:phase', { phase: 0, name: 'explore', agent: 'explorer' })
      await log('explore', `🚀 Explorer agent launching headless browser...`)
      await log('explore', `🌐 Navigating to ${targetUrl}`)

      let explorationResult;
      try {
        console.log(`[PIPELINE SERVICE] Calling explorerService.explore()`);
        explorationResult = await explorerService.explore(targetUrl, {
          log: (...a) => log('explore', ...a)
        });
        console.log(`[PIPELINE SERVICE] explorerService.explore() finished successfully`);
      } catch (exploreError) {
        console.error(`[PIPELINE SERVICE] explorerService.explore() CRASHED:`, exploreError);
        throw exploreError;
      }

      await query(
        'UPDATE projects SET pages_discovered = $1, elements_found = $2, page_type = $3, updated_at = NOW() WHERE id = $4',
        [explorationResult.pagesCount, explorationResult.elementsCount, explorationResult.pageType || null, projectId]
      )
      await log('explore', `✅ Explored ${explorationResult.pagesCount} pages, ${explorationResult.elementsCount} elements`, 'success', 'explorer')

      // ── PHASE 2: UNDERSTAND ──────────────────────────────────────────────────
      emit('pipeline:phase', { phase: 1, name: 'understand', agent: 'analyst' })
      await log('understand', '🧠 Analyst agent identifying user flows...')

      let userFlows = []
      try {
        userFlows = await aiService.identifyUserFlows(explorationResult, projectId)
        await log('understand', `✅ Identified ${userFlows.length} user flows`, 'success', 'analyst')
      } catch (e) {
        await log('understand', `⚠️  Flow analysis failed (continuing): ${e.message}`, 'warn', 'analyst')
        userFlows = [{ name: 'Main flow', steps: [], elements: {} }]
      }

      // ── PHASE 3: CODEBASE (optional) ─────────────────────────────────────────
      let codebaseContext = null
      if (analyzeCodebase) {
        emit('pipeline:phase', { phase: 2, name: 'codebase', agent: 'analyst' })
        await log('codebase', '🔍 Analyst agent parsing codebase...')
        try {
          codebaseContext = await aiService.analyzeCodebase(projectId, {
            log: (...a) => log('codebase', ...a, 'analyst')
          })
          await log('codebase', `✅ Parsed ${codebaseContext.fileCount} files`, 'success', 'analyst')
        } catch (e) {
          await log('codebase', `⚠️  Codebase analysis failed (continuing): ${e.message}`, 'warn', 'analyst')
        }
      }

      // ── PHASE 4: GENERATE SCENARIOS ───────────────────────────────────────────
      emit('pipeline:phase', { phase: 3, name: 'generate', agent: 'generator' })
      await log('generate', '⚙️  Generator agent creating test scenarios...')

      const scenarios = await aiService.generateScenarios({
        explorationResult, userFlows, codebaseContext, requirement, framework, projectId
      })
      await log('generate', `✅ Generated ${scenarios.length} test scenarios`, 'success', 'generator')
      emit('pipeline:scenarios', { count: scenarios.length, scenarios: scenarios.slice(0, 5) })

      // ── PHASE 5: WRITE SCRIPTS ────────────────────────────────────────────────
      emit('pipeline:phase', { phase: 4, name: 'script', agent: 'generator' })
      await log('script', `✍️  Generator agent writing ${framework} test scripts...`)

      const { suiteId, scripts } = await aiService.generateScripts({
        projectId, scenarios, framework, codebaseContext, explorationResult
      })
      await log('script', `✅ Generated ${Object.keys(scripts).length} files`, 'success', 'generator')
      emit('pipeline:scripts', { fileCount: Object.keys(scripts).length, files: Object.keys(scripts) })

      // ── PHASE 6: EXECUTE ──────────────────────────────────────────────────────
      emit('pipeline:phase', { phase: 5, name: 'execute', agent: 'executor' })
      await log('execute', `🏃 Executor agent running ${framework} suite...`)

      let executionResults = { summary: { passed: 0, failed: 0, total: scenarios.length } }
      try {
        executionResults = await executorService.execute({
          suiteId, projectId, framework, scripts,
          baseUrl: targetUrl,
          onTestDone: async (test) => {
            const icon = test.status === 'pass' ? '✅' : '❌'
            emit('pipeline:test', { ...test })
            await log('execute',
              `${icon} ${test.id} ${test.status.toUpperCase().padEnd(5)} — ${test.name} (${test.duration}ms)`,
              test.status === 'pass' ? 'success' : 'error', 'executor'
            )
          },
        })
        const { passed, failed, total } = executionResults.summary
        await log('execute', `🏁 Suite: ${passed}/${total} passed`, failed === 0 ? 'success' : 'warn', 'executor')
      } catch (e) {
        await log('execute', `⚠️  Execution failed (report will still be generated): ${e.message}`, 'warn', 'executor')
      }

      // ── PHASE 7: REPORT ───────────────────────────────────────────────────────
      emit('pipeline:phase', { phase: 6, name: 'report', agent: 'orchestrator' })
      await log('report', '📊 Orchestrator generating final report...')

      let report = null
      try {
        report = await reportService.generate({ projectId, suiteId, executionResults })
        await log('report', '✅ Report ready', 'success', 'orchestrator')
      } catch (e) {
        await log('report', `⚠️  Report generation failed: ${e.message}`, 'warn', 'orchestrator')
      }

      // ── STORE to memory ───────────────────────────────────────────────────────
      try {
        const { passed, total } = executionResults.summary
        await aiService.storeMemory(projectId, null, 'pattern',
          `Run complete: ${scenarios.length} scenarios, ${passed}/${total} passed, framework: ${framework}`,
          { framework, passRate: total > 0 ? Math.round(passed / total * 100) : 0 }
        )
      } catch { /* non-fatal */ }

      await query("UPDATE projects SET status = 'done', updated_at = NOW() WHERE id = $1", [projectId])
      emit('pipeline:completed', { projectId, summary: executionResults.summary, reportId: report?.id })
      return { suiteId, report }

    } catch (err) {
      logger.error('Pipeline error:', err)
      await query("UPDATE projects SET status = 'error', updated_at = NOW() WHERE id = $1", [projectId])
      emit('pipeline:error', { message: err.message })
      throw err
    }
  }
}

module.exports = new PipelineService()
