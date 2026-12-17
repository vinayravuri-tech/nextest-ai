'use strict'
/**
 * "Paste cases" provider: no connection needed. Works for ANY tool that can export
 * cases (Jira/Xray, Zephyr, spreadsheets, ...). Cases are sent with the request.
 */
const { normalizeCase } = require('../caseModel')

module.exports = {
  id: 'manual',
  kind: 'test-management',
  label: 'Paste cases (JSON)',
  description: 'No connection: paste cases exported from any tool.',
  secretLabel: '',
  noConnection: true,
  fields: [],
  create() {
    return {
      async test() { return { ok: true, message: 'Nothing to connect' } },
      async fetchCase() { throw new Error('The manual provider has no remote cases') },
    }
  },
  parseManual(cases) {
    if (!Array.isArray(cases) || !cases.length) throw new Error('Provide a non-empty array of cases')
    return cases.slice(0, 200).map((c, i) => normalizeCase({ ...c, id: c.id ?? `M${i + 1}` }))
  },
}
