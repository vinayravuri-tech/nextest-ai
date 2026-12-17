'use strict'
/** Azure DevOps Services / Server (TFS) Git repositories. */
const { request, IntegrationError } = require('../http')
const { validateBaseUrl } = require('../security')

const ZERO = '0000000000000000000000000000000000000000'

function create({ config, secret }) {
  const baseUrl = validateBaseUrl(config.baseUrl, 'Server URL')
  const project = String(config.project || '').trim()
  const repository = String(config.repository || '').trim()
  if (!project || !repository) throw new Error('Project and repository are required')
  const apiVersion = String(config.apiVersion || '5.0').trim()
  const headers = { Authorization: `Basic ${Buffer.from(`:${secret}`).toString('base64')}`, Accept: 'application/json' }
  const repoUrl = `${baseUrl}/${encodeURIComponent(project)}/_apis/git/repositories/${encodeURIComponent(repository)}`
  const webUrl = `${baseUrl}/${encodeURIComponent(project)}/_git/${encodeURIComponent(repository)}`
  const norm = (p) => '/' + String(p).replace(/^[\\/]+/, '')
  const av = { 'api-version': apiVersion }

  const api = {
    async info() { return (await request({ url: repoUrl, headers, secret, params: av })).data },
    async tip(branch) {
      const res = await request({ url: `${repoUrl}/refs`, headers, secret, params: { filter: `heads/${branch}`, ...av } })
      const ref = (res.data?.value || []).find(r => r.name === `refs/heads/${branch}`)
      return ref?.objectId || null
    },
  }

  return {
    async test() {
      const info = await api.info()
      return { ok: true, message: `Connected to repository "${info.name}" (default branch ${String(info.defaultBranch || '').replace('refs/heads/', '') || 'unknown'})` }
    },
    async defaultBranch() {
      const info = await api.info()
      return String(info.defaultBranch || 'refs/heads/main').replace('refs/heads/', '')
    },
    async listFiles({ branch }) {
      const res = await request({
        url: `${repoUrl}/items`, headers, secret,
        params: { scopePath: '/', recursionLevel: 'Full', 'versionDescriptor.version': branch, 'versionDescriptor.versionType': 'branch', ...av },
      })
      return (res.data?.value || []).filter(i => !i.isFolder && i.path).map(i => ({ path: i.path.replace(/^\//, ''), size: Number(i.size) || 0 }))
    },
    async getFile(path, branch) {
      try {
        const res = await request({
          url: `${repoUrl}/items`, headers: { ...headers, Accept: 'text/plain' }, secret, responseType: 'text',
          params: { path: norm(path), includeContent: 'true', 'versionDescriptor.version': branch, 'versionDescriptor.versionType': 'branch', ...av },
        })
        return typeof res.data === 'string' ? res.data : JSON.stringify(res.data)
      } catch (e) { if (e instanceof IntegrationError && e.status === 404) return null; throw e }
    },
    async exists(path, branch) { return (await this.getFile(path, branch)) !== null },
    async createBranch(newBranch, fromBranch) {
      const from = await api.tip(fromBranch)
      if (!from) throw new Error(`Base branch "${fromBranch}" not found`)
      if (await api.tip(newBranch)) throw new Error(`Branch "${newBranch}" already exists. Choose another branch name.`)
      await request({
        method: 'POST', url: `${repoUrl}/refs`, headers, secret, params: av,
        data: [{ name: `refs/heads/${newBranch}`, oldObjectId: ZERO, newObjectId: from }],
      })
      return from
    },
    async pushFiles({ branch, files, message, baseBranch }) {
      const oldObjectId = (await api.tip(branch)) || ZERO
      const changes = []
      for (const f of files) {
        changes.push({
          changeType: (await this.exists(f.path, baseBranch || branch)) ? 'edit' : 'add',
          item: { path: norm(f.path) },
          newContent: { content: Buffer.from(f.content, 'utf8').toString('base64'), contentType: 'base64encoded' },
        })
      }
      const res = await request({
        method: 'POST', url: `${repoUrl}/pushes`, headers, secret, params: av,
        data: { refUpdates: [{ name: `refs/heads/${branch}`, oldObjectId }], commits: [{ comment: message, changes }] },
      })
      return { commitId: res.data?.commits?.[0]?.commitId || null }
    },
    async createPullRequest({ sourceBranch, targetBranch, title, description, draft }) {
      const body = { sourceRefName: `refs/heads/${sourceBranch}`, targetRefName: `refs/heads/${targetBranch}`, title, description }
      let isDraft = Boolean(draft)
      let res
      try {
        res = await request({ method: 'POST', url: `${repoUrl}/pullrequests`, headers, secret, params: av, data: { ...body, ...(isDraft ? { isDraft: true } : {}) } })
      } catch (e) {
        // Older Azure DevOps Server versions do not know "isDraft": fall back to a WIP title.
        if (!(isDraft && e instanceof IntegrationError && e.status === 400)) throw e
        isDraft = false
        res = await request({ method: 'POST', url: `${repoUrl}/pullrequests`, headers, secret, params: av, data: { ...body, title: `WIP: ${title}` } })
      }
      const id = res.data?.pullRequestId
      return { id, url: `${webUrl}/pullrequest/${id}`, draft: isDraft }
    },
  }
}

module.exports = {
  id: 'azure-devops-git',
  kind: 'repo',
  label: 'Azure DevOps Git / TFS',
  description: 'Read conventions from, and open pull requests in, an Azure DevOps or TFS Git repository.',
  secretLabel: 'Personal Access Token (needs Code: Read & Write)',
  fields: [
    { key: 'baseUrl', label: 'Server URL', type: 'url', required: true, placeholder: 'https://dev.azure.com/yourorg  or  https://tfs.company.com/tfs/Collection' },
    { key: 'project', label: 'Project', type: 'text', required: true },
    { key: 'repository', label: 'Repository', type: 'text', required: true, placeholder: 'automation-tests' },
    { key: 'apiVersion', label: 'API version (optional)', type: 'text', required: false, placeholder: '5.0' },
  ],
  create,
}
