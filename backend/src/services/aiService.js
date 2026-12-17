'use strict'
/**
 * NEXTEST AI Service — Multi-Agent Orchestration
 * =================================================
 * Upgraded with PentAGI-inspired patterns:
 *
 *  1. Flexible LLM provider  → OpenAI / Anthropic / Ollama / HuggingFace
 *  2. Tool-calling loop      → Agent calls tools iteratively until done
 *  3. Reflector pattern      → When agent produces text, redirect to tool use
 *  4. Chain summarization    → Compress old messages when context grows too large
 *  5. Agent memory           → Store findings in DB for cross-run recall
 *  6. Self-healing selectors → AI-powered broken selector recovery
 *
 * ── Which LLM to use? ────────────────────────────────────────────────────────
 *  Set LLM_PROVIDER in .env — no code changes needed to switch providers.
 *  See .env.example for all options.
 * ─────────────────────────────────────────────────────────────────────────────
 */
const axios = require('axios')
const { query } = require('../db/connection')
const logger = require('../utils/logger')
const scriptTemplateService = require('./scriptTemplateService')

// ── AI Engine (Python) — optional; when set, pipeline uses it for scenarios/scripts ─
const AI_ENGINE_URL = (process.env.AI_ENGINE_URL || '').replace(/\/$/, '')
const AI_ENGINE_SECRET = process.env.AI_ENGINE_SECRET || ''

// ── LLM Config (from .env) ────────────────────────────────────────────────────
const LLM_PROVIDER = process.env.LLM_PROVIDER || 'huggingface'   // openai|anthropic|ollama|huggingface
const LLM_API_KEY = process.env.LLM_API_KEY || ''
const LLM_MODEL = process.env.LLM_MODEL || ''
const LLM_BASE_URL = process.env.LLM_BASE_URL || ''

// HuggingFace-specific (used when LLM_PROVIDER=huggingface)
const HF_TOKEN = process.env.HF_TOKEN || ''
const HF_MODEL = process.env.HF_MODEL || 'microsoft/Phi-4-mini-instruct'
const HF_FALLBACKS = [
  'microsoft/Phi-4-mini-instruct',          // Fully open access - no gating
  'mistralai/Mistral-7B-Instruct-v0.3',     // Fully open access
  'HuggingFaceH4/zephyr-7b-beta',           // Fully open access
  'Qwen/Qwen2.5-Coder-32B-Instruct',        // Requires HF license accept
  'meta-llama/Llama-3.3-70B-Instruct',      // Requires HF license accept
]

// Agent behaviour limits (PentAGI-style)
const MAX_ITERATIONS = parseInt(process.env.MAX_AGENT_ITERATIONS || '20')
const MAX_CHAIN_CHARS = 40_000  // summarize chain when it exceeds this

// Reflector message — used when agent produces text instead of JSON action
const REFLECTOR_MSG =
  'You must respond with a valid JSON action object. ' +
  'Do not write explanatory prose. Respond ONLY with JSON.'

function getLLMRuntimeConfig() {
  const provider = (process.env.LLM_PROVIDER || LLM_PROVIDER || 'huggingface').toLowerCase()
  const cfg = {
    provider,
    model: process.env.LLM_MODEL || LLM_MODEL || '',
    baseUrl: process.env.LLM_BASE_URL || LLM_BASE_URL || '',
    hasApiKey: Boolean((process.env.LLM_API_KEY || LLM_API_KEY || '').trim()),
    hasHfToken: Boolean((process.env.HF_TOKEN || HF_TOKEN || '').trim()),
    hf: {
      model: process.env.HF_MODEL || HF_MODEL,
      fallbacks: HF_FALLBACKS,
      routerBaseUrl: 'https://router.huggingface.co/v1/chat/completions',
    },
    defaults: {
      openaiModel: 'gpt-4o-mini',
      anthropicModel: 'claude-haiku-4-5-20251001',
      ollamaModel: 'llama3.2',
    },
  }

  const isConfigured =
    (provider === 'huggingface' && cfg.hasHfToken) ||
    ((provider === 'openai' || provider === 'anthropic') && cfg.hasApiKey) ||
    (provider === 'ollama') // local - keyless

  return { ...cfg, isConfigured }
}

async function pingLLM({ timeoutMs = 8000 } = {}) {
  const cfg = getLLMRuntimeConfig()
  const startedAt = Date.now()

  // Quick provider-specific checks (no secrets returned)
  try {
    if (cfg.provider === 'ollama') {
      const base = cfg.baseUrl || 'http://localhost:11434'
      const resp = await axios.get(`${base}/api/tags`, { timeout: timeoutMs })
      const models = (resp.data?.models || []).map(m => m.name).filter(Boolean)
      return {
        ok: true,
        provider: cfg.provider,
        latencyMs: Date.now() - startedAt,
        models: models.slice(0, 25),
      }
    }

    if (!cfg.isConfigured) {
      return {
        ok: false,
        provider: cfg.provider,
        latencyMs: Date.now() - startedAt,
        error: 'LLM provider is not configured (missing token/key).',
      }
    }

    // Minimal LLM call (fast + structured) — validates network + auth + model routing
    const system = 'Respond with ONLY the JSON object {"ok": true}.'
    const text = await callLLM(system, [{ role: 'user', content: 'ping' }], 32)
    const parsed = extractJSON(text)
    return {
      ok: Boolean(parsed?.ok),
      provider: cfg.provider,
      latencyMs: Date.now() - startedAt,
      rawPreview: String(text || '').slice(0, 120),
    }
  } catch (e) {
    return {
      ok: false,
      provider: cfg.provider,
      latencyMs: Date.now() - startedAt,
      error: e?.message || 'Ping failed',
    }
  }
}

// ── Universal LLM caller ──────────────────────────────────────────────────────
// Providers tried after the primary one fails, e.g. LLM_FALLBACKS=anthropic,openai
const LLM_FALLBACKS = (process.env.LLM_FALLBACKS || '')
  .split(',').map(s => s.trim().toLowerCase()).filter(Boolean)

function _anthropicKey() { return (process.env.ANTHROPIC_API_KEY || '').trim() || (LLM_PROVIDER === 'anthropic' ? (LLM_API_KEY || '').trim() : '') }
function _anthropicToken() { return (process.env.ANTHROPIC_AUTH_TOKEN || '').trim() }

/** True when a provider has what it needs, so we skip unconfigured fallbacks silently. */
function _providerReady(provider) {
  switch (provider) {
    case 'anthropic': return Boolean(_anthropicKey() || _anthropicToken())
    case 'openai': return Boolean((LLM_API_KEY || '').trim())
    case 'ollama': return true
    default: return Boolean((process.env.HF_TOKEN || HF_TOKEN || '').trim())
  }
}

function _callProvider(provider, systemPrompt, messages, maxTokens) {
  switch (provider) {
    case 'openai': return _callOpenAI(systemPrompt, messages, maxTokens)
    case 'anthropic': return _callAnthropic(systemPrompt, messages, maxTokens)
    case 'ollama': return _callOllama(systemPrompt, messages, maxTokens)
    default: return _callHuggingFace(systemPrompt, messages, maxTokens)
  }
}

// Primary provider first, then each configured fallback. Throws the first error if all fail.
async function callLLM(systemPrompt, messages, maxTokens = 3000) {
  const chain = [LLM_PROVIDER, ...LLM_FALLBACKS.filter(p => p !== LLM_PROVIDER)]
  let firstError
  for (let i = 0; i < chain.length; i++) {
    const provider = chain[i]
    if (i > 0 && !_providerReady(provider)) continue
    try {
      return await _callProvider(provider, systemPrompt, messages, maxTokens)
    } catch (e) {
      firstError = firstError || e
      const next = chain.slice(i + 1).find(_providerReady)
      logger.warn(`LLM provider "${provider}" failed: ${e?.message || e}${next ? ` — falling back to "${next}"` : ''}`)
    }
  }
  throw firstError || new Error('No LLM provider available')
}

async function _callOpenAI(system, messages, maxTokens) {
  const base = LLM_BASE_URL || 'https://api.openai.com/v1'
  const resp = await axios.post(`${base}/chat/completions`, {
    model: LLM_MODEL || 'gpt-4o-mini',
    messages: [{ role: 'system', content: system }, ...messages],
    max_tokens: maxTokens,
    temperature: 0.2,
  }, {
    headers: { Authorization: `Bearer ${LLM_API_KEY}`, 'Content-Type': 'application/json' },
    timeout: 120_000,
  })
  return resp.data?.choices?.[0]?.message?.content || ''
}

async function _callAnthropic(system, messages, maxTokens) {
  // Works with api.anthropic.com or any Anthropic-compatible enterprise gateway.
  const base = (process.env.ANTHROPIC_BASE_URL || 'https://api.anthropic.com').replace(/\/$/, '')
  const token = _anthropicToken()
  const headers = {
    'anthropic-version': '2023-06-01',
    'content-type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : { 'x-api-key': _anthropicKey() }),
  }
  const model = process.env.ANTHROPIC_MODEL
    || (LLM_PROVIDER === 'anthropic' && LLM_MODEL) || 'claude-haiku-4-5-20251001'
  const resp = await axios.post(`${base}/v1/messages`, {
    model, max_tokens: maxTokens, system, messages,
  }, { headers, timeout: 120_000 })
  return resp.data?.content?.[0]?.text || ''
}

async function _callOllama(system, messages, maxTokens) {
  const base = LLM_BASE_URL || 'http://localhost:11434'
  const resp = await axios.post(`${base}/api/chat`, {
    model: LLM_MODEL || 'llama3.2',
    messages: [{ role: 'system', content: system }, ...messages],
    stream: false,
    options: { num_predict: maxTokens },
  }, { timeout: 180_000 })
  return resp.data?.message?.content || ''
}

async function _callHuggingFace(system, messages, maxTokens) {
  const allMessages = [{ role: 'system', content: system }, ...messages]
  const modelsToTry = [HF_MODEL, ...HF_FALLBACKS.filter(m => m !== HF_MODEL)]

  for (const model of modelsToTry) {
    try {
      const url = `https://router.huggingface.co/v1/chat/completions`
      const resp = await axios.post(url, {
        model, messages: allMessages, max_tokens: maxTokens, temperature: 0.2, stream: false,
      }, {
        headers: {
          Authorization: `Bearer ${HF_TOKEN}`,
          'Content-Type': 'application/json',
        },
        timeout: 120_000,
      })
      return resp.data?.choices?.[0]?.message?.content || ''
    } catch (err) {
      const status = err.response?.status
      if (status === 429 || status === 503) {
        logger.warn(`HF rate limit on ${model}, trying fallback...`)
        await new Promise(r => setTimeout(r, 2000))
        continue
      }
      logger.warn(`HF error on ${model}: ${err.message}`)
      continue
    }
  }
  logger.error('All LLM calls failed')
  return ''
}

// ── JSON extraction ────────────────────────────────────────────────────────────
function extractJSON(text) {
  if (!text || typeof text !== 'string') return null
  const cleaned = text.replace(/```json\n?/g, '').replace(/```\n?/g, '').trim()
  const arrMatch = cleaned.match(/\[[\s\S]*\]/)
  const objMatch = cleaned.match(/\{[\s\S]*\}/)
  const match = arrMatch || objMatch
  if (!match) return null
  let raw = match[0]
  try { return JSON.parse(raw) } catch {
    try {
      raw = raw.replace(/,(\s*[}\]])/g, '$1')
      return JSON.parse(raw)
    } catch { return null }
  }
}

// ── AI Engine HTTP client (scenarios + scripts) ─────────────────────────────────
async function callAIEngineScenarios({ explorationResult, userFlows, codebaseContext, requirement, framework }) {
  if (!AI_ENGINE_URL) return null
  try {
    const resp = await axios.post(
      `${AI_ENGINE_URL}/generate/scenarios`,
      {
        exploration_data: explorationResult || {},
        user_flows: userFlows || [],
        codebase_context: codebaseContext || {},
        requirement: requirement || 'Cover critical user paths',
        framework: framework || 'playwright',
      },
      {
        headers: {
          'Content-Type': 'application/json',
          'X-Engine-Secret': AI_ENGINE_SECRET,
        },
        timeout: 600_000,
      }
    )
    if (resp.data?.success && Array.isArray(resp.data?.scenarios) && resp.data.scenarios.length > 0) {
      logger.info(`AI Engine returned ${resp.data.scenarios.length} scenarios`)
      return resp.data.scenarios
    }
  } catch (err) {
    logger.warn('AI Engine scenarios failed (falling back to LLM):', err.message)
  }
  return null
}

async function callAIEngineScripts({ scenarios, framework, baseUrl, codebaseContext }) {
  if (!AI_ENGINE_URL) return null
  try {
    const resp = await axios.post(
      `${AI_ENGINE_URL}/generate/scripts`,
      {
        scenarios: scenarios || [],
        framework: framework || 'playwright',
        base_url: baseUrl || 'https://example.com',
        codebase_context: codebaseContext || {},
      },
      {
        headers: {
          'Content-Type': 'application/json',
          'X-Engine-Secret': AI_ENGINE_SECRET,
        },
        timeout: 600_000,
      }
    )
    if (resp.data?.success && resp.data?.scripts && typeof resp.data.scripts === 'object' && Object.keys(resp.data.scripts).length > 0) {
      logger.info(`AI Engine returned ${Object.keys(resp.data.scripts).length} script files`)
      return resp.data.scripts
    }
  } catch (err) {
    logger.warn('AI Engine scripts failed (falling back to LLM/template):', err.message)
  }
  return null
}

// ── Chain summarization (PentAGI pattern) ─────────────────────────────────────
// When message history grows too large, summarize the middle section.
// Keeps first user message + last 4 messages + adds a summary in between.
async function maybeSummarizeChain(chain) {
  const totalChars = chain.reduce((s, m) => s + (m.content || '').length, 0)
  if (totalChars < MAX_CHAIN_CHARS || chain.length <= 6) return chain

  logger.info(`Chain at ${totalChars} chars — summarizing`)

  const toSummarize = chain.slice(1, -4)
  const summaryText = await callLLM(
    'Summarize these agent actions concisely. Preserve all key findings, decisions, selectors, and test data discovered.',
    [{ role: 'user', content: JSON.stringify(toSummarize).slice(0, 6000) }],
    512
  )
  const summary = {
    role: 'assistant',
    content: `[SUMMARIZED ${toSummarize.length} steps] ${summaryText}`,
  }
  return [chain[0], summary, ...chain.slice(-4)]
}

// ── Agent memory store/recall ─────────────────────────────────────────────────
async function storeMemory(projectId, taskId, type, content, metadata = {}) {
  try {
    await query(
      `INSERT INTO agent_memories (project_id, task_id, mem_type, content, metadata)
       VALUES ($1, $2, $3, $4, $5)`,
      [projectId, taskId, type, content, JSON.stringify(metadata)]
    )
  } catch (e) {
    logger.warn('Memory store failed (non-fatal):', e.message)
  }
}

async function recallMemories(projectId, type, limit = 5) {
  try {
    const rows = await query(
      `SELECT content, metadata FROM agent_memories
       WHERE project_id = $1 AND mem_type = $2
       ORDER BY created_at DESC LIMIT $3`,
      [projectId, type, limit]
    )
    return rows.rows
  } catch { return [] }
}

// ── Save chain message to DB ───────────────────────────────────────────────────
async function saveChainMsg(taskId, projectId, role, content, toolName = null, isSummary = false) {
  try {
    await query(
      `INSERT INTO agent_chains (task_id, project_id, role, content, tool_name, is_summary)
       VALUES ($1, $2, $3, $4, $5, $6)`,
      [taskId, projectId, role, content.slice(0, 10000), toolName, isSummary]
    )
  } catch { /* non-fatal */ }
}

// ── Create / update agent task row ────────────────────────────────────────────
async function createAgentTask(projectId, phase, agentType) {
  const row = await query(
    `INSERT INTO agent_tasks (project_id, phase, agent_type, status, started_at)
     VALUES ($1, $2, $3, 'running', NOW()) RETURNING id`,
    [projectId, phase, agentType]
  )
  return row.rows[0].id
}

async function finishAgentTask(taskId, output, error = null) {
  await query(
    `UPDATE agent_tasks SET status = $2, output = $3, error = $4, finished_at = NOW()
     WHERE id = $1`,
    [taskId, error ? 'failed' : 'completed', JSON.stringify(output), error]
  )
}

// ──────────────────────────────────────────────────────────────────────────────
//  AGENT: User Flow Identifier
//  Analyzes exploration data, returns structured user flows
// ──────────────────────────────────────────────────────────────────────────────
async function identifyUserFlows(explorationResult, projectId) {
  const taskId = projectId ? await createAgentTask(projectId, 'understand', 'analyst') : null
  const chain = []
  let result = []

  // Build a concise, safe exploration summary (never empty)
  const explorationSummary = {
    url: explorationResult.baseUrl || 'Unknown URL',
    title: explorationResult.pages?.[0]?.title || 'Website',
    pagesFound: explorationResult.pagesCount || 1,
    forms: (explorationResult.forms || []).slice(0, 5),
    inputs: (explorationResult.inputs || []).slice(0, 10).map(i => ({
      type: i.type, name: i.name, placeholder: i.placeholder, selector: i.selector
    })),
    buttons: (explorationResult.buttons || []).slice(0, 10).map(b => ({
      text: b.text, type: b.type, selector: b.selector
    })),
    navigation: (explorationResult.navigation || []).slice(0, 8).map(n => ({
      href: n.href, text: n.text
    })),
    htmlSnippet: (explorationResult.htmlSnippet || '').slice(0, 500),
  }

  // If truly empty (0 elements, 0 forms, 0 navigation) — synthesize basic flows from URL alone
  const hasRealData = explorationSummary.inputs.length > 0 ||
    explorationSummary.buttons.length > 0 ||
    explorationSummary.forms.length > 0 ||
    explorationSummary.navigation.length > 0

  if (!hasRealData) {
    logger.warn('identifyUserFlows: No elements found, using synthesized flows from URL')
    const defaultFlows = [
      {
        name: 'Homepage Visit',
        steps: ['Navigate to homepage', 'Verify page loads successfully', 'Check page title is visible'],
        elements: { page: 'body' }
      },
      {
        name: 'Navigation Test',
        steps: ['Load the website', 'Verify navigation is accessible', 'Check that the URL responds with HTTP 200'],
        elements: {}
      }
    ]
    if (taskId) await finishAgentTask(taskId, { flows: defaultFlows })
    return defaultFlows
  }

  const system = `You are the NEXTEST Analyst Agent. Analyze website exploration data and identify distinct user flows for automated E2E test generation.
Output a JSON array of flows. Each flow must have: name, steps (array of strings), elements (object mapping element names to CSS selectors).
Example: [{"name":"Login","steps":["Navigate to /login","Enter email","Enter password","Click login button"],"elements":{"email":"#email","password":"#password","submit":"button[type=submit]"}}]
Respond with ONLY the JSON array. No markdown, no explanation.`

  const promptPayload = JSON.stringify(explorationSummary).slice(0, 2500)
  const prompt = `Website exploration data:\n${promptPayload}\n\nIdentify all testable user flows. Output ONLY a JSON array.`
  chain.push({ role: 'user', content: prompt })
  if (taskId) await saveChainMsg(taskId, projectId, 'user', prompt)

  for (let i = 0; i < MAX_ITERATIONS; i++) {
    const summarized = await maybeSummarizeChain(chain)
    let text = ''
    try {
      text = await callLLM(system, summarized, 2000)
    } catch (llmErr) {
      logger.warn('LLM call failed in identifyUserFlows:', llmErr.message)
      break
    }

    chain.push({ role: 'assistant', content: text })
    if (taskId) await saveChainMsg(taskId, projectId, 'assistant', text)

    const parsed = extractJSON(text)
    if (parsed && Array.isArray(parsed) && parsed.length > 0) {
      result = parsed
      break
    }
    // Reflector: agent went off-course
    chain.push({ role: 'user', content: REFLECTOR_MSG })
  }

  if (taskId) {
    await finishAgentTask(taskId, { flows: result })
    for (const flow of result.slice(0, 3)) {
      await storeMemory(projectId, taskId, 'pattern', `User flow: ${flow.name} — ${(flow.steps || []).join(' → ')}`)
    }
  }

  return result.length ? result : [
    { name: 'Main flow', steps: ['Navigate to homepage', 'Interact with main feature', 'Verify result'], elements: {} },
    { name: 'Navigation', steps: ['Visit website', 'Browse navigation links', 'Verify pages load'], elements: {} }
  ]
}

// ──────────────────────────────────────────────────────────────────────────────
//  AGENT: Codebase Analyst
// ──────────────────────────────────────────────────────────────────────────────
async function analyzeCodebase(projectId, opts = {}) {
  const { log } = opts
  const rows = await query(
    'SELECT analysis_data FROM codebase_analyses WHERE project_id = $1 ORDER BY created_at DESC LIMIT 1',
    [projectId]
  )
  if (!rows.rows.length) return { frameworks: [], fileCount: 0, missingCoverage: [] }

  const data = rows.rows[0].analysis_data
  const taskId = await createAgentTask(projectId, 'codebase', 'analyst')

  // Recall past patterns for this project
  const pastPatterns = await recallMemories(projectId, 'pattern', 3)
  const contextHint = pastPatterns.length
    ? `Past patterns found:\n${pastPatterns.map(p => p.content).join('\n')}`
    : ''

  const system = `You are the NEXTEST Analyst Agent. Analyze codebase data to find test coverage gaps.
${contextHint}
Respond ONLY with JSON: {"gaps": ["...", "..."], "critical_paths": ["..."], "frameworks": ["..."]}`

  const chain = [{ role: 'user', content: `Codebase data:\n${JSON.stringify(data).slice(0, 3000)}\n\nFind coverage gaps.` }]
  let gaps = []

  for (let i = 0; i < 5; i++) {
    const text = await callLLM(system, chain, 1000)
    chain.push({ role: 'assistant', content: text })
    const parsed = extractJSON(text)
    if (parsed?.gaps) { gaps = parsed.gaps; break }
    chain.push({ role: 'user', content: REFLECTOR_MSG })
  }

  await finishAgentTask(taskId, { gaps })
  if (gaps.length) {
    await storeMemory(projectId, taskId, 'finding', `Coverage gaps: ${gaps.slice(0, 3).join(', ')}`)
  }

  return {
    frameworks: data.frameworks || [],
    fileCount: data.total_files || 0,
    missingCoverage: gaps,
    ...data,
  }
}

// ──────────────────────────────────────────────────────────────────────────────
//  AGENT: Scenario Generator
//  Iterative tool-calling loop with reflector + chain summarization
// ──────────────────────────────────────────────────────────────────────────────
async function generateScenarios({ explorationResult, userFlows, codebaseContext, requirement, framework, projectId }) {
  const taskId = projectId ? await createAgentTask(projectId, 'generate', 'generator') : null

  // Prefer AI Engine (Python) when available — tuned for E2E scenario generation
  const engineScenarios = await callAIEngineScenarios({
    explorationResult, userFlows, codebaseContext, requirement, framework,
  })
  if (engineScenarios && engineScenarios.length > 0) {
    if (taskId) {
      await finishAgentTask(taskId, { scenarios: engineScenarios })
      for (const s of engineScenarios.slice(0, 5)) {
        await storeMemory(projectId, taskId, 'scenario',
          `${s.id || s.name}: ${s.name} — ${(s.steps || []).join(' → ').slice(0, 150)}`)
      }
    }
    return engineScenarios
  }

  // Recall similar past scenarios
  const pastScenarios = projectId ? await recallMemories(projectId, 'scenario', 3) : []
  const pastContext = pastScenarios.length
    ? `Similar past scenarios:\n${pastScenarios.map(p => p.content).join('\n')}`
    : ''

  const system = `You are an ENTERPRISE-LEVEL QA Architect generating test scenarios for Fortune 500 companies.

${pastContext}

Your scenarios MUST meet STRICT ENTERPRISE STANDARDS:

✅ COMPREHENSIVE COVERAGE:
1. Happy Path (positive flows)
2. Negative Testing (invalid inputs, error states)
3. Boundary Testing (edge cases, limits)
4. Security Testing (injection, XSS, auth bypass)
5. Performance Testing (load times, timeouts)
6. Accessibility Testing (WCAG compliance)
7. Cross-browser Testing
8. Mobile Responsiveness

✅ RISK-BASED PRIORITIZATION:
- CRITICAL: Login, Payments, Data Loss, Security
- HIGH: Core Features, User Registration, Checkout
- MEDIUM: Secondary Features, UI Elements
- LOW: Cosmetic, Non-critical

✅ LOCATOR STRATEGY (Priority Order):
1. data-testid (BEST - stable, semantic)
2. id (GOOD - if unique and stable)
3. name (GOOD - for forms)
4. aria-label (GOOD - accessibility)
5. role + accessible name (GOOD)
6. CSS class (AVOID - fragile)
7. XPath (LAST RESORT - brittle)

✅ SCENARIO QUALITY:
- Clear, actionable steps
- Specific expected results
- Preconditions stated
- Test data specified
- Error messages defined
- Rollback/cleanup steps

✅ ENTERPRISE REQUIREMENTS:
- Data privacy compliance (GDPR, CCPA)
- Security best practices
- Performance benchmarks
- Accessibility standards (WCAG 2.1 AA)
- Cross-platform compatibility

Return ONLY a JSON array of 12-20 comprehensive test scenarios:

[{
  "id": "TC-001",
  "name": "Descriptive test name",
  "type": "functional|negative|boundary|security|performance|accessibility|ui",
  "priority": "critical|high|medium|low",
  "riskLevel": "critical|high|medium|low",
  "preconditions": ["User is logged in", "Test data exists"],
  "steps": [
    "Navigate to login page",
    "Enter valid email: test@example.com",
    "Enter valid password",
    "Click login button",
    "Wait for dashboard to load"
  ],
  "expectedResult": "User successfully logged in and redirected to dashboard with welcome message",
  "locators": {
    "emailInput": "[data-testid='email-input']",
    "passwordInput": "[data-testid='password-input']",
    "loginButton": "[data-testid='login-button']"
  },
  "testData": {
    "validEmail": "test@example.com",
    "validPassword": "SecurePass123!"
  },
  "tags": ["smoke", "regression", "authentication"]
}]

GENERATE ENTERPRISE-GRADE SCENARIOS THAT WILL PASS QA REVIEW.`

  const exploStr = JSON.stringify(explorationResult || {}).slice(0, 2000)
  const flowStr = JSON.stringify(userFlows || []).slice(0, 1000)
  const codeStr = JSON.stringify(codebaseContext || {}).slice(0, 800)
  const prompt = `Website data: ${exploStr}\nUser flows: ${flowStr}\nCodebase: ${codeStr}\nRequirement: ${requirement || 'Cover critical paths'}\nFramework: ${framework}\n\nGenerate 12-20 ENTERPRISE-GRADE test scenarios covering:
- Happy paths (positive flows)
- Negative testing (invalid inputs, errors)
- Boundary testing (edge cases)
- Security testing (injection, XSS, auth)
- Accessibility testing (WCAG)
- Performance testing (load times)

Output as JSON array with complete scenario details.`

  const chain = [{ role: 'user', content: prompt }]
  if (taskId) await saveChainMsg(taskId, projectId, 'user', prompt)

  let scenarios = []

  for (let i = 0; i < MAX_ITERATIONS; i++) {
    const summarized = await maybeSummarizeChain(chain)
    const text = await callLLM(system, summarized, 3000)
    chain.push({ role: 'assistant', content: text })
    if (taskId) await saveChainMsg(taskId, projectId, 'assistant', text)

    const parsed = extractJSON(text)
    if (parsed && Array.isArray(parsed) && parsed.length > 0) {
      scenarios = parsed
      break
    }
    // Reflector
    const reflector = `${REFLECTOR_MSG} You must output the JSON array of test scenarios.`
    chain.push({ role: 'user', content: reflector })
    if (taskId) await saveChainMsg(taskId, projectId, 'user', reflector)
  }

  if (taskId) {
    await finishAgentTask(taskId, { scenarios })
    for (const s of scenarios.slice(0, 5)) {
      await storeMemory(projectId, taskId, 'scenario',
        `${s.id}: ${s.name} — ${s.steps?.join(' → ').slice(0, 150)}`)
    }
  }

  return scenarios.length ? scenarios : _defaultScenarios({ explorationResult, requirement })
}

// ──────────────────────────────────────────────────────────────────────────────
//  AGENT: Script Generator
// ──────────────────────────────────────────────────────────────────────────────
async function generateScripts({ projectId, scenarios, framework, codebaseContext, explorationResult }) {
  const taskId = projectId ? await createAgentTask(projectId, 'script', 'generator') : null

  // Recall past selectors / patterns for this project
  const pastSelectors = projectId ? await recallMemories(projectId, 'selector', 3) : []
  const selectorHint = pastSelectors.length
    ? `Known working selectors:\n${pastSelectors.map(p => p.content).join('\n')}`
    : ''

  const system = `You are an ENTERPRISE-LEVEL Test Automation Architect at a Fortune 500 company.

Your generated code MUST pass strict PR review standards:

✅ CODE QUALITY REQUIREMENTS:
- Follow industry best practices (SOLID, DRY, KISS)
- Use TypeScript/ES6+ modern syntax
- Implement proper error handling and retries
- Add comprehensive JSDoc comments
- Use meaningful variable/function names
- Follow team coding standards

✅ TEST ARCHITECTURE:
- Page Object Model (POM) pattern - MANDATORY
- Separate concerns: tests, pages, fixtures, utilities
- Reusable helper functions
- Data-driven approach with fixtures
- Environment-agnostic configuration

✅ RELIABILITY:
- Explicit waits (NO hard-coded sleeps)
- Proper element visibility checks
- Network idle states
- Retry mechanisms for flaky operations
- Graceful error handling

✅ MAINTAINABILITY:
- Clear test descriptions
- Logical test organization
- Parameterized tests where applicable
- Easy to debug with detailed logs
- Self-documenting code

✅ CI/CD READY:
- Parallel execution support
- Screenshot/video on failure
- Detailed HTML reports
- Environment variable configuration
- Docker-compatible

${selectorHint}

Return ONLY a JSON object mapping file paths to PRODUCTION-READY file contents.

For 'playwright' (NodeJS/TypeScript):
{
  "tests/example.spec.ts": "// Enterprise-grade test with POM",
  "pages/BasePage.ts": "// Base page with common methods",
  "pages/LoginPage.ts": "// Specific page object",
  "fixtures/testData.ts": "// Test data fixtures",
  "utils/helpers.ts": "// Reusable utilities",
  "playwright.config.ts": "// Complete config with retries, screenshots, parallel",
  "package.json": "// All dependencies",
  "tsconfig.json": "// TypeScript config",
  ".env.example": "// Environment variables",
  "README.md": "// Setup and run instructions"
}

For 'python-playwright' or 'python-selenium' (Pytest):
{
  "tests/test_example.py": "// Enterprise pytest with fixtures",
  "pages/base_page.py": "// Base page class",
  "pages/login_page.py": "// Specific page",
  "fixtures/conftest.py": "// Pytest fixtures",
  "data/test_data.py": "// Test data",
  "utils/helpers.py": "// Utilities",
  "requirements.txt": "// All dependencies with versions",
  "pytest.ini": "// Pytest configuration",
  ".env.example": "// Environment variables",
  "README.md": "// Documentation"
}

For 'java-selenium' or 'java-playwright' (Maven/TestNG):
{
  "pom.xml": "// Complete Maven with all plugins",
  "src/test/java/base/BaseTest.java": "// Base test with setup/teardown",
  "src/test/java/pages/BasePage.java": "// Base page",
  "src/test/java/pages/LoginPage.java": "// Page object",
  "src/test/java/tests/LoginTest.java": "// Test class",
  "src/test/java/utils/ConfigReader.java": "// Config utility",
  "src/test/java/utils/DriverFactory.java": "// WebDriver factory",
  "src/test/resources/config.properties": "// Configuration",
  "src/test/resources/testng.xml": "// TestNG suite",
  "README.md": "// Documentation"
}

GENERATE COMPLETE, PRODUCTION-READY CODE THAT WILL PASS PR REVIEW.`

  const chain = [{
    role: 'user',
    content: `Framework: ${framework}\nBase URL: ${explorationResult?.baseUrl || 'https://example.com'}\n\nScenarios to implement:\n${JSON.stringify(scenarios).slice(0, 3000)}\n\nGenerate COMPLETE, PRODUCTION-READY test project with:
- TypeScript/modern syntax
- Page Object Model architecture
- Proper error handling and retries
- Comprehensive JSDoc comments
- Test data fixtures
- Utility helpers
- CI/CD configuration
- Complete documentation

Code MUST pass enterprise PR review standards.`
  }]
  if (taskId) await saveChainMsg(taskId, projectId, 'user', chain[0].content)

  // Persist suite + cases FIRST so execution can update by case UUID (enterprise-grade mapping)
  let suiteId = null
  const caseMap = []
  const scenarioArr = Array.isArray(scenarios) ? scenarios : []
  if (projectId) {
    const suiteName = `${framework} Suite — ${new Date().toISOString().slice(0, 19).replace('T', ' ')}`
    const suiteRow = await query(
      `INSERT INTO test_suites (project_id, name, framework, status)
       VALUES ($1, $2, $3, 'generated') RETURNING id`,
      [projectId, suiteName, framework]
    )
    suiteId = suiteRow.rows[0].id

    for (const s of scenarioArr) {
      const name = String(s.name || s.id || 'Generated test').slice(0, 500)
      const steps = Array.isArray(s.steps) ? s.steps : []
      const type = String(s.type || 'functional').slice(0, 50)
      const row = await query(
        `INSERT INTO test_cases (suite_id, name, status, steps, type)
         VALUES ($1, $2, 'pending', $3, $4) RETURNING id`,
        [suiteId, name, JSON.stringify(steps), type]
      )
      caseMap.push({
        caseId: row.rows[0].id,
        scenarioId: s.id || null,
        name,
        type,
      })
    }
  }

  const baseUrl = explorationResult?.baseUrl || explorationResult?.uiMap?.url || 'https://example.com'

  // Prefer AI Engine (Python) when available — tuned for E2E script generation
  let scripts = await callAIEngineScripts({
    scenarios: scenarioArr,
    framework,
    baseUrl,
    codebaseContext,
  })
  if (scripts && Object.keys(scripts).length > 0) {
    // Add case map and persist (same as below)
    scripts = { ...scripts }
    scripts['nextest_case_map.json'] = JSON.stringify({
      suiteId,
      framework,
      baseUrl,
      generatedAt: new Date().toISOString(),
      cases: caseMap,
    }, null, 2)
    if (projectId && suiteId) {
      for (const [filePath, content] of Object.entries(scripts)) {
        await query(
          `INSERT INTO generated_scripts (suite_id, file_path, content)
           VALUES ($1, $2, $3)`,
          [suiteId, filePath, typeof content === 'string' ? content : JSON.stringify(content)]
        )
      }
    }
    if (taskId) await finishAgentTask(taskId, { fileCount: Object.keys(scripts).length })
    return { suiteId, scripts, caseMap }
  }

  scripts = {}

  for (let i = 0; i < MAX_ITERATIONS; i++) {
    const summarized = await maybeSummarizeChain(chain)
    const text = await callLLM(system, summarized, 6000)
    chain.push({ role: 'assistant', content: text })
    if (taskId) await saveChainMsg(taskId, projectId, 'assistant', text)

    const parsed = extractJSON(text)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) && Object.keys(parsed).length > 0) {
      scripts = parsed
      break
    }
    chain.push({ role: 'user', content: REFLECTOR_MSG + ' Output the JSON map of file paths to file contents.' })
  }

  // Deterministic fallback: generate a complete runnable suite without LLM
  if (!scripts || Object.keys(scripts).length === 0) {
    scripts = scriptTemplateService.generate({
      framework,
      explorationResult,
      scenarios,
      caseMap,
      fallbackBaseUrl: explorationResult?.baseUrl,
    })
  }

  // Always include a machine-readable case mapping in the generated project
  scripts['nextest_case_map.json'] = JSON.stringify({
    suiteId,
    framework,
    baseUrl,
    generatedAt: new Date().toISOString(),
    cases: caseMap,
  }, null, 2)

  // Persist scripts
  if (projectId && suiteId) {
    for (const [filePath, content] of Object.entries(scripts)) {
      await query(
        `INSERT INTO generated_scripts (suite_id, file_path, content)
         VALUES ($1, $2, $3)`,
        [suiteId, filePath, content]
      )
    }
  }

  if (taskId) await finishAgentTask(taskId, { scriptFiles: Object.keys(scripts) })
  return { suiteId, scripts }
}

// ──────────────────────────────────────────────────────────────────────────────
//  AGENT: Selector Healer (Self-Healing Tests)
//  When a test selector breaks, AI finds the best replacement
// ──────────────────────────────────────────────────────────────────────────────
async function healSelector({ projectId, brokenSelector, domSnapshot, elementPurpose }) {
  const system = `You are the NEXTEST Selector Healer. A test selector broke — find the best reliable replacement.
Prefer data-testid attributes. Return ONLY JSON:
{"primary": "best-selector", "confidence": 90, "alternatives": ["sel-2", "sel-3"], "reasoning": "why"}`

  const chain = [{
    role: 'user',
    content: `Broken: ${brokenSelector}\nPurpose: ${elementPurpose}\nDOM: ${(domSnapshot || '').slice(0, 2000)}\n\nFind reliable replacement selector.`
  }]

  let result = { primary: brokenSelector, confidence: 0, alternatives: [], reasoning: 'Analysis failed' }

  for (let i = 0; i < 5; i++) {
    const text = await callLLM(system, chain, 400)
    chain.push({ role: 'assistant', content: text })
    const parsed = extractJSON(text)
    if (parsed?.primary) { result = parsed; break }
    chain.push({ role: 'user', content: REFLECTOR_MSG })
  }

  // Save healing to DB
  try {
    await query(
      `INSERT INTO selector_healings (project_id, broken_selector, healed_selector, confidence, alternatives)
       VALUES ($1, $2, $3, $4, $5)`,
      [projectId, brokenSelector, result.primary, result.confidence || 0, JSON.stringify(result.alternatives || [])]
    )
    if (projectId && result.confidence > 70) {
      await storeMemory(projectId, null, 'selector',
        `Healed: ${brokenSelector} → ${result.primary} (confidence: ${result.confidence}%)`)
    }
  } catch { /* non-fatal */ }

  return result
}

// ── Fallback generators (when LLM fails completely) ───────────────────────────
function _defaultScenarios({ explorationResult, requirement } = {}) {
  const req = String(requirement || '').toLowerCase()
  const pageType = explorationResult?.pageType || explorationResult?.uiMap?.pageType || 'general'
  const inputs = Array.isArray(explorationResult?.inputs) ? explorationResult.inputs : []
  const buttons = Array.isArray(explorationResult?.buttons) ? explorationResult.buttons : []

  const pickInput = (pred) => inputs.find(pred) || null
  const pickButton = (pred) => buttons.find(pred) || null

  const email = pickInput(i => String(i.type).toLowerCase() === 'email' || /email/.test(String(i.name || i.placeholder)))
  const password = pickInput(i => String(i.type).toLowerCase() === 'password')
  const submit = pickButton(b => /login|sign in|submit|continue|next|register|sign up/.test(String(b.text || ''))) || buttons[0] || null

  const locators = {
    ...(email?.bestLocator?.selector ? { email: email.bestLocator.selector } : {}),
    ...(password?.bestLocator?.selector ? { password: password.bestLocator.selector } : {}),
    ...(submit?.bestLocator?.selector ? { submit: submit.bestLocator.selector } : {}),
  }

  const wantsLogin = pageType === 'login' || req.includes('login') || req.includes('sign in') || (email && password)
  const highRisk = wantsLogin || req.includes('payment') || req.includes('checkout') || pageType === 'checkout'

  const base = [
    {
      id: 'TC-001',
      name: 'Homepage loads successfully',
      type: 'functional',
      priority: 'high',
      riskLevel: highRisk ? 'high' : 'medium',
      preconditions: [],
      steps: ['Navigate to base URL', 'Wait for DOMContentLoaded', 'Verify page body is visible'],
      expectedResult: 'Page loads without errors and main content is visible',
      locators,
      tags: ['smoke', 'regression'],
    },
    {
      id: 'TC-002',
      name: 'Navigation links are present and clickable',
      type: 'functional',
      priority: 'medium',
      riskLevel: 'medium',
      preconditions: [],
      steps: ['Locate navigation area', 'Click first available navigation links (if present)', 'Verify page does not crash'],
      expectedResult: 'Navigation interactions work and pages remain responsive',
      locators,
      tags: ['ui', 'regression'],
    },
    {
      id: 'TC-003',
      name: 'Form fields accept input (basic)',
      type: 'functional',
      priority: 'medium',
      riskLevel: 'medium',
      preconditions: [],
      steps: ['Find first input field', 'Type a sample value', 'Verify value is set'],
      expectedResult: 'Input accepts text as expected',
      locators,
      tags: ['ui'],
    },
    {
      id: 'TC-004',
      name: 'Empty submission shows validation (if form exists)',
      type: 'negative',
      priority: highRisk ? 'high' : 'medium',
      riskLevel: highRisk ? 'high' : 'medium',
      preconditions: [],
      steps: ['Attempt to submit form without filling required fields', 'Observe validation state/messages'],
      expectedResult: 'Validation prevents submission and shows an error/required state',
      locators,
      tags: ['negative', 'validation'],
    },
    {
      id: 'TC-005',
      name: 'Boundary: long input values are handled',
      type: 'boundary',
      priority: 'medium',
      riskLevel: 'medium',
      preconditions: [],
      steps: ['Enter a long string (e.g., 256+ chars) into a text input', 'Submit if possible'],
      expectedResult: 'App handles boundary input safely without crash',
      locators,
      tags: ['boundary'],
    },
    {
      id: 'TC-006',
      name: 'Security: basic SQL injection strings are rejected/neutralized',
      type: 'security',
      priority: highRisk ? 'high' : 'medium',
      riskLevel: highRisk ? 'critical' : 'high',
      preconditions: [],
      steps: ['Enter common SQLi payload in inputs', 'Submit if possible', 'Verify no sensitive data is exposed'],
      expectedResult: 'No injection behavior; user sees safe error/normal behavior',
      locators,
      tags: ['security'],
    },
    {
      id: 'TC-007',
      name: 'Security: basic XSS strings are rejected/escaped',
      type: 'security',
      priority: highRisk ? 'high' : 'medium',
      riskLevel: highRisk ? 'critical' : 'high',
      preconditions: [],
      steps: ['Enter `<script>alert(1)</script>` into text input', 'Submit if possible', 'Verify no script executes'],
      expectedResult: 'Payload is escaped/ignored and no alert runs',
      locators,
      tags: ['security'],
    },
    {
      id: 'TC-008',
      name: 'Performance: initial page load is within acceptable threshold',
      type: 'performance',
      priority: 'low',
      riskLevel: 'low',
      preconditions: [],
      steps: ['Navigate to base URL', 'Measure DOMContentLoaded time'],
      expectedResult: 'Load completes under a reasonable threshold (baseline measurement)',
      locators,
      tags: ['performance'],
    },
    {
      id: 'TC-009',
      name: 'Accessibility: page has a title and renders without layout shift',
      type: 'accessibility',
      priority: 'low',
      riskLevel: 'low',
      preconditions: [],
      steps: ['Navigate to base URL', 'Verify document.title is set', 'Verify visible content exists'],
      expectedResult: 'Basic accessibility and UX signals present',
      locators,
      tags: ['accessibility'],
    },
  ]

  const loginSet = [
    {
      id: 'TC-010',
      name: 'Login: valid credentials path (if applicable)',
      type: 'functional',
      priority: 'critical',
      riskLevel: 'critical',
      preconditions: [],
      steps: ['Navigate to login page', 'Enter email', 'Enter password', 'Click submit', 'Verify post-login state'],
      expectedResult: 'User is authenticated and redirected to expected page',
      locators,
      tags: ['authentication', 'smoke'],
    },
    {
      id: 'TC-011',
      name: 'Login: invalid password shows error',
      type: 'negative',
      priority: 'high',
      riskLevel: 'high',
      preconditions: [],
      steps: ['Navigate to login page', 'Enter valid email', 'Enter invalid password', 'Click submit', 'Verify error message'],
      expectedResult: 'Login fails with clear error and no session is created',
      locators,
      tags: ['authentication', 'negative'],
    },
    {
      id: 'TC-012',
      name: 'Login: rate limiting / lockout behavior (basic)',
      type: 'security',
      priority: 'high',
      riskLevel: 'high',
      preconditions: [],
      steps: ['Attempt repeated failed logins', 'Observe response / messaging'],
      expectedResult: 'System throttles or responds safely (no unlimited brute-force)',
      locators,
      tags: ['security', 'authentication'],
    },
  ]

  if (wantsLogin) return [...base, ...loginSet]

  const out = [...base]
  while (out.length < 12) {
    const i = out.length
    out.push({
      id: `TC-${String(i + 1).padStart(3, '0')}`,
      name: `Generated scenario ${i + 1}`,
      type: 'functional',
      priority: 'medium',
      riskLevel: 'medium',
      preconditions: [],
      steps: ['Navigate to base URL', 'Verify page loads'],
      expectedResult: 'Page visible',
      locators,
      tags: ['generated'],
    })
  }
  return out
}

function _defaultScripts(framework, scenarios) {
  const tests = scenarios.map(s =>
    `  test('${s.id}: ${s.name}', async ({ page }) => {\n    await page.goto('/')\n    // ${s.steps?.join(' → ')}\n    await expect(page.locator('body')).toBeVisible()\n  })`
  ).join('\n\n')
  return {
    'tests/generated.spec.js': `import { test, expect } from '@playwright/test'\n\ntest.describe('NEXTEST Suite', () => {\n${tests}\n})`,
    'playwright.config.js': `import { defineConfig } from '@playwright/test'\nexport default defineConfig({ use: { headless: true, screenshot: 'only-on-failure' } })`,
    'package.json': JSON.stringify({ scripts: { test: 'playwright test' }, devDependencies: { '@playwright/test': '^1.44.0' } }, null, 2),
  }
}

// ── Exports (same interface as before — backward compatible) ──────────────────
module.exports = {
  // LLM
  callLLM,
  extractJSON,
  getLLMRuntimeConfig,
  pingLLM,
  // Agents
  identifyUserFlows,
  analyzeCodebase,
  generateScenarios,
  generateScripts,
  healSelector,
  // Memory
  storeMemory,
  recallMemories,
}
