'use strict'
/** TestRail (Cloud or Server). Uses the v2 API with email + API key. */
const { request } = require('../http')
const { validateBaseUrl } = require('../security')
const { normalizeCase } = require('../caseModel')

const PRIORITY = { 1: 4, 2: 3, 3: 2, 4: 1 } // TestRail priority_id (1 low .. 4 critical) -> 1..4 where 1 is most important

function create({ config, secret }) {
  const baseUrl = validateBaseUrl(config.baseUrl, 'TestRail URL')
  const email = String(config.email || '').trim()
  if (!email) throw new Error('Email is required')
  const headers = { Authorization: `Basic ${Buffer.from(`${email}:${secret}`).toString('base64')}`, 'Content-Type': 'application/json' }
  const api = (path) => `${baseUrl}/index.php?/api/v2/${path}`

  return {
    async test() {
      const res = await request({ url: api('get_projects'), headers, secret })
      const n = (res.data?.projects || res.data || []).length
      return { ok: true, message: `Connected. ${n} project(s) visible` }
    },
    async fetchCase(rawId) {
      const id = String(rawId).replace(/\D/g, '')
      if (!id) throw new Error(`"${rawId}" is not a valid case ID (e.g. C123 or 123)`)
      const { data: c } = await request({ url: api(`get_case/${id}`), headers, secret })
      let steps = Array.isArray(c.custom_steps_separated)
        ? c.custom_steps_separated.map((s, i) => ({ n: i + 1, action: s.content, expected: s.expected }))
        : []
      if (!steps.length && c.custom_steps) steps = [{ n: 1, action: c.custom_steps, expected: c.custom_expected || '' }]
      return normalizeCase({
        id,
        title: c.title,
        priority: PRIORITY[c.priority_id] ?? null,
        module: c.section_id ? `section ${c.section_id}` : '',
        description: c.custom_preconds || '',
        url: `${baseUrl}/index.php?/cases/view/${id}`,
        steps,
      })
    },
  }
}

module.exports = {
  id: 'testrail',
  kind: 'test-management',
  label: 'TestRail',
  description: 'Test cases from TestRail Cloud or Server.',
  secretLabel: 'API key',
  fields: [
    { key: 'baseUrl', label: 'TestRail URL', type: 'url', required: true, placeholder: 'https://yourcompany.testrail.io' },
    { key: 'email', label: 'Account email', type: 'text', required: true, placeholder: 'you@company.com' },
  ],
  create,
}
