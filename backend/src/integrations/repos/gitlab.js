'use strict'
/** GitLab.com and self-managed GitLab. Opens a merge request (shown as a PR in the UI). */
const { request, IntegrationError } = require('../http')
const { validateBaseUrl } = require('../security')

function create({ config, secret }) {
  const baseUrl = validateBaseUrl(config.baseUrl || 'https://gitlab.com', 'GitLab URL')
  const projectPath = String(config.project || '').trim()
  if (!projectPath) throw new Error('Project path or ID is required')
  const headers = { 'PRIVATE-TOKEN': secret, Accept: 'application/json' }
  const p = `${baseUrl}/api/v4/projects/${encodeURIComponent(projectPath)}`

  const get = (path, params) => request({ url: `${p}${path}`, headers, secret, params })
  const exists404 = async (fn) => { try { return await fn() } catch (e) { if (e instanceof IntegrationError && e.status === 404) return null; throw e } }

  return {
    async test() {
      const info = (await get('')).data
      return { ok: true, message: `Connected to ${info.path_with_namespace} (default branch ${info.default_branch})` }
    },
    async defaultBranch() { return (await get('')).data.default_branch },
    async listFiles({ branch }) {
      const out = []
      for (let page = 1; page <= 100; page++) {
        const res = await get('/repository/tree', { ref: branch, recursive: true, per_page: 100, page })
        out.push(...res.data.filter(i => i.type === 'blob').map(i => ({ path: i.path, size: 0 })))
        if (!res.headers['x-next-page']) break
      }
      return out
    },
    async getFile(path, branch) {
      const res = await exists404(() => request({ url: `${p}/repository/files/${encodeURIComponent(path)}/raw`, headers, secret, params: { ref: branch }, responseType: 'text' }))
      return res ? (typeof res.data === 'string' ? res.data : JSON.stringify(res.data)) : null
    },
    async exists(path, branch) { return (await this.getFile(path, branch)) !== null },
    async createBranch(newBranch, fromBranch) {
      const taken = await exists404(() => get(`/repository/branches/${encodeURIComponent(newBranch)}`))
      if (taken) throw new Error(`Branch "${newBranch}" already exists. Choose another branch name.`)
      await request({ method: 'POST', url: `${p}/repository/branches`, headers, secret, params: { branch: newBranch, ref: fromBranch } })
      return fromBranch
    },
    async pushFiles({ branch, files, message, baseBranch }) {
      const actions = []
      for (const f of files) {
        actions.push({ action: (await this.exists(f.path, baseBranch || branch)) ? 'update' : 'create', file_path: f.path, content: f.content })
      }
      const res = await request({ method: 'POST', url: `${p}/repository/commits`, headers, secret, data: { branch, commit_message: message, actions } })
      return { commitId: res.data?.id || null }
    },
    async createPullRequest({ sourceBranch, targetBranch, title, description, draft }) {
      const res = await request({
        method: 'POST', url: `${p}/merge_requests`, headers, secret,
        data: { source_branch: sourceBranch, target_branch: targetBranch, title: draft ? `Draft: ${title}` : title, description },
      })
      return { id: res.data.iid, url: res.data.web_url, draft: Boolean(draft) }
    },
  }
}

module.exports = {
  id: 'gitlab',
  kind: 'repo',
  label: 'GitLab',
  description: 'GitLab.com or self-managed GitLab (merge requests).',
  secretLabel: 'Personal / project access token (api scope)',
  fields: [
    { key: 'baseUrl', label: 'GitLab URL', type: 'url', required: false, placeholder: 'https://gitlab.com' },
    { key: 'project', label: 'Project path or ID', type: 'text', required: true, placeholder: 'group/automation-tests' },
  ],
  create,
}
