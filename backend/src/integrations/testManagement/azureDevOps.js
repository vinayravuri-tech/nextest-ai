'use strict'
/** Azure DevOps Services and Azure DevOps Server / TFS (on-prem) test cases. */
const { request } = require('../http')
const { validateBaseUrl } = require('../security')
const { normalizeCase, stripHtml } = require('../caseModel')

/** Steps live as XML in Microsoft.VSTS.TCM.Steps; each <step> holds action + expected as escaped HTML. */
function parseSteps(xml) {
  if (!xml) return []
  const steps = []
  const stepRe = /<step\b[^>]*>([\s\S]*?)<\/step>/gi
  let m
  while ((m = stepRe.exec(xml))) {
    const parts = [...m[1].matchAll(/<parameterizedString\b[^>]*>([\s\S]*?)<\/parameterizedString>/gi)].map(p => p[1])
    steps.push({ n: steps.length + 1, action: stripHtml(parts[0] || ''), expected: stripHtml(parts[1] || '') })
  }
  return steps
}

function create({ config, secret }) {
  const baseUrl = validateBaseUrl(config.baseUrl, 'Server URL')
  const project = String(config.project || '').trim()
  if (!project) throw new Error('Project is required')
  const apiVersion = String(config.apiVersion || '5.0').trim()
  const headers = {
    Authorization: `Basic ${Buffer.from(`:${secret}`).toString('base64')}`,
    Accept: 'application/json',
  }
  const root = `${baseUrl}/${encodeURIComponent(project)}`

  async function fetchCase(rawId) {
    const id = String(rawId).replace(/\D/g, '')
    if (!id) throw new Error(`"${rawId}" is not a valid work item ID`)
    const res = await request({
      url: `${root}/_apis/wit/workitems/${id}`, headers, secret,
      params: { $expand: 'all', 'api-version': apiVersion },
    })
    const f = res.data?.fields || {}
    const type = f['System.WorkItemType']
    if (type && !/test case/i.test(type)) throw new Error(`Work item ${id} is a "${type}", not a Test Case`)
    const area = String(f['System.AreaPath'] || '')
    return normalizeCase({
      id,
      title: f['System.Title'],
      priority: f['Microsoft.VSTS.Common.Priority'],
      module: area.split('\\').pop(),
      description: f['System.Description'],
      url: res.data?._links?.html?.href || `${root}/_workitems/edit/${id}`,
      steps: parseSteps(f['Microsoft.VSTS.TCM.Steps']),
    })
  }

  return {
    async test() {
      const res = await request({ url: `${baseUrl}/_apis/projects/${encodeURIComponent(project)}`, headers, secret, params: { 'api-version': apiVersion } })
      return { ok: true, message: `Connected to project "${res.data?.name || project}"` }
    },
    fetchCase,
  }
}

module.exports = {
  id: 'azure-devops',
  kind: 'test-management',
  label: 'Azure DevOps / TFS',
  description: 'Test Cases from Azure DevOps Services or an on-prem Azure DevOps Server / TFS.',
  secretLabel: 'Personal Access Token (needs Work Items: Read)',
  fields: [
    { key: 'baseUrl', label: 'Server URL', type: 'url', required: true, placeholder: 'https://dev.azure.com/yourorg  or  https://tfs.company.com/tfs/Collection', help: 'Organization (cloud) or collection (on-prem) URL, without the project.' },
    { key: 'project', label: 'Project', type: 'text', required: true, placeholder: 'MyProject' },
    { key: 'apiVersion', label: 'API version (optional)', type: 'text', required: false, placeholder: '5.0', help: 'Leave empty for 5.0. Use 7.1 on recent cloud/Server versions if needed.' },
  ],
  create,
  _internal: { parseSteps },
}
