'use strict'
const { callLLM } = require('./aiService')

const EXT = { java: 'java', typescript: 'ts', javascript: 'js', python: 'py', csharp: 'cs' }

const pascal = (s) => String(s).replace(/[^A-Za-z0-9]+/g, ' ').trim().split(/\s+/).map(w => w[0].toUpperCase() + w.slice(1)).join('') || 'Case'
const snake = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
const kebab = (s) => snake(s).replace(/_/g, '-')

function baseName(c, conv) {
  const slug = `${c.id}_${c.title}`.slice(0, 60)
  switch (conv.language) {
    case 'java': case 'csharp': {
      const n = `TC${pascal(c.id)}${pascal(c.title).slice(0, 40)}`
      return /Test$/.test(conv.fileNaming) || /suffix/.test(conv.fileNaming) ? `${n}Test` : n
    }
    case 'python': return `test_${snake(slug)}`
    default: return `${kebab(slug)}.spec`
  }
}

function extractCode(text) {
  const m = String(text).match(/```[a-zA-Z#+]*\n([\s\S]*?)```/)
  return (m ? m[1] : String(text)).trim() + '\n'
}

function buildPrompt(c, conv) {
  const samples = conv.samples.map(s => `--- ${s.role.toUpperCase()}: ${s.path}\n${s.content}`).join('\n\n')
  const system = [
    `You write automated UI test scripts that must look as if the repository's own engineers wrote them.`,
    `Language: ${conv.language}. Framework: ${conv.framework || 'match the samples'}.`,
    `Follow the style, imports, annotations, base class, waits, logging and assertion helpers of the SAMPLES exactly.`,
    `Reuse page objects/helpers that appear in the samples. Never invent page objects, locators or URLs: where something is unknown write a clear TODO comment.`,
    `Output ONE complete source file in a single fenced code block, nothing else.`,
  ].join('\n')
  const steps = c.steps.length ? c.steps.map(s => `${s.n}. ${s.action}${s.expected ? `  => EXPECTED: ${s.expected}` : ''}`).join('\n') : '(no steps provided)'
  const user = `REPOSITORY CONVENTIONS: ${conv.summary}\n${conv.packagePrefix ? `Package: ${conv.packagePrefix}\n` : ''}\nSAMPLES:\n${samples || '(none)'}\n\nTEST CASE ${c.id}: ${c.title}\nPriority: ${c.priority || ''}  Module: ${c.module || ''}\n${c.description ? `Description: ${c.description}\n` : ''}STEPS:\n${steps}\n\nWrite the automated script for this case.`
  return { system, user }
}

function postProcess(code, c, conv, name) {
  const warnings = []
  let out = code
  if (conv.language === 'java') {
    out = out.replace(/(public\s+(?:final\s+)?class\s+)\w+/, `$1${name}`)
    if (conv.packagePrefix) {
      const pkg = conv.testDir ? `${conv.packagePrefix}` : conv.packagePrefix
      out = /^package\s/m.test(out) ? out.replace(/^package\s+[\w.]+;/m, `package ${pkg};`) : `package ${pkg};\n\n${out}`
    }
  }
  if (/TODO/.test(out)) warnings.push('Contains TODO markers: review locators/helpers before merging')
  if (!c.steps.length) warnings.push('Case had no steps; script is a skeleton')
  if (out.length < 80) warnings.push('Output looks too short')
  return { content: out, warnings }
}

async function generateOne(c, conv, repo) {
  const ext = EXT[conv.language] || 'txt'
  const name = baseName(c, conv)
  let path = `${conv.testDir ? conv.testDir + '/' : ''}${name}.${ext}`
  for (let i = 2; await repo.exists(path, conv.branch); i++) path = `${conv.testDir ? conv.testDir + '/' : ''}${name}${i}.${ext}`
  const { system, user } = buildPrompt(c, conv)
  const text = await callLLM(system, [{ role: 'user', content: user }], 3500)
  const { content, warnings } = postProcess(extractCode(text), c, conv, path.split('/').pop().replace(/\.\w+$/, ''))
  return { caseId: c.id, path, content, language: conv.language, status: 'ok', warnings }
}

/** Generates scripts, 2 at a time. A failing case never blocks the others. */
async function generate(cases, conv, repo, concurrency = 2) {
  const out = new Array(cases.length)
  let next = 0
  await Promise.all(Array.from({ length: Math.min(concurrency, cases.length) }, async () => {
    while (next < cases.length) {
      const i = next++
      try { out[i] = await generateOne(cases[i], conv, repo) }
      catch (e) { out[i] = { caseId: cases[i].id, path: '', content: '', language: conv.language, status: 'error', warnings: [], error: e.message } }
    }
  }))
  return out
}

module.exports = { generate, _internal: { baseName, extractCode, buildPrompt, postProcess } }
