'use strict'
/** GitHub.com and GitHub Enterprise Server. */
const { request, IntegrationError } = require('../http')
const { validateBaseUrl } = require('../security')

function create({ config, secret }) {
  const owner = String(config.owner || '').trim()
  const repo = String(config.repo || '').trim()
  if (!owner || !repo) throw new Error('Owner and repository are required')
  const apiBase = validateBaseUrl(config.apiUrl || 'https://api.github.com', 'API URL')
  const headers = { Authorization: `Bearer ${secret}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'nextest-ai' }
  const r = `${apiBase}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`
  const enc = (p) => String(p).split('/').map(encodeURIComponent).join('/')

  const get = (path, params) => request({ url: `${r}${path}`, headers, secret, params }).then(x => x.data)
  const post = (path, data, method = 'POST') => request({ method, url: `${r}${path}`, headers, secret, data }).then(x => x.data)
  const tip = async (branch) => {
    try { return (await get(`/git/ref/heads/${enc(branch)}`)).object.sha } catch (e) { if (e instanceof IntegrationError && e.status === 404) return null; throw e }
  }

  return {
    async test() {
      const info = await get('')
      return { ok: true, message: `Connected to ${info.full_name} (default branch ${info.default_branch})${info.permissions && !info.permissions.push ? ' - WARNING: token has no push access' : ''}` }
    },
    async defaultBranch() { return (await get('')).default_branch },
    async listFiles({ branch }) {
      const t = await get(`/git/trees/${enc(branch)}`, { recursive: 1 })
      return (t.tree || []).filter(i => i.type === 'blob').map(i => ({ path: i.path, size: i.size || 0 }))
    },
    async getFile(path, branch) {
      try {
        const res = await request({ url: `${r}/contents/${enc(path)}`, headers: { ...headers, Accept: 'application/vnd.github.raw+json' }, secret, params: { ref: branch }, responseType: 'text' })
        return typeof res.data === 'string' ? res.data : JSON.stringify(res.data)
      } catch (e) { if (e instanceof IntegrationError && e.status === 404) return null; throw e }
    },
    async exists(path, branch) { return (await this.getFile(path, branch)) !== null },
    async createBranch(newBranch, fromBranch) {
      const from = await tip(fromBranch)
      if (!from) throw new Error(`Base branch "${fromBranch}" not found`)
      if (await tip(newBranch)) throw new Error(`Branch "${newBranch}" already exists. Choose another branch name.`)
      await post('/git/refs', { ref: `refs/heads/${newBranch}`, sha: from })
      return from
    },
    async pushFiles({ branch, files, message }) {
      const parent = await tip(branch)
      const parentCommit = await get(`/git/commits/${parent}`)
      const tree = await post('/git/trees', { base_tree: parentCommit.tree.sha, tree: files.map(f => ({ path: f.path, mode: '100644', type: 'blob', content: f.content })) })
      const commit = await post('/git/commits', { message, tree: tree.sha, parents: [parent] })
      await post(`/git/refs/heads/${enc(branch)}`, { sha: commit.sha }, 'PATCH')
      return { commitId: commit.sha }
    },
    async createPullRequest({ sourceBranch, targetBranch, title, description, draft }) {
      const pr = await post('/pulls', { title, head: sourceBranch, base: targetBranch, body: description, draft: Boolean(draft) })
      return { id: pr.number, url: pr.html_url, draft: Boolean(pr.draft) }
    },
  }
}

module.exports = {
  id: 'github',
  kind: 'repo',
  label: 'GitHub',
  description: 'GitHub.com or GitHub Enterprise Server repository.',
  secretLabel: 'Personal access token (repo scope, or fine-grained: Contents + Pull requests write)',
  fields: [
    { key: 'owner', label: 'Owner / organization', type: 'text', required: true, placeholder: 'my-org' },
    { key: 'repo', label: 'Repository', type: 'text', required: true, placeholder: 'automation-tests' },
    { key: 'apiUrl', label: 'API URL (optional)', type: 'url', required: false, placeholder: 'https://api.github.com', help: 'For GitHub Enterprise Server use https://HOST/api/v3.' },
  ],
  create,
}
