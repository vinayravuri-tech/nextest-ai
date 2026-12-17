# Import cases → generate scripts → raise a PR

NEXTEST AI can pull test cases from **your own test-management tool**, write automation scripts for them **in the style of your existing repository**, and open a **pull request**. It is company-neutral: nothing is hard-wired to one vendor, and each user saves their own connections.

**UI:** sidebar → *Import cases* (`/import`).

## Flow

1. **Connect** a test-management tool (where case IDs live) and a Git repo (where scripts go). Or choose *Paste cases* and skip the connection.
2. **Fetch** by case IDs (max 50 per request).
3. **Learn conventions**: the server reads the repo (language, framework, test and page-object folders, base class, package, file naming) and picks a few sample files as few-shot examples. Sample contents stay on the server.
4. **Generate** one script per case. A failing case never blocks the others. Unknown locators become `TODO` comments, never invented page objects.
5. **Review**, tick the files you want, then **raise the PR**. PRs are *draft by default* and the API refuses to create one unless `confirm: true` is sent.

## Built-in providers

| Kind | id | Tool |
|---|---|---|
| test-management | `azure-devops` | Azure DevOps Services / Server / TFS (Test Case work items, PAT) |
| test-management | `testrail` | TestRail Cloud / Server (email + API key) |
| test-management | `manual` | Paste cases exported from anything (Jira/Xray, Zephyr, spreadsheets) |
| repo | `azure-devops-git` | Azure DevOps / TFS Git |
| repo | `github` | GitHub.com / GitHub Enterprise |
| repo | `gitlab` | GitLab.com / self-managed (merge request) |

## Security

- Tokens are encrypted at rest (AES-256-GCM). Set `INTEGRATION_SECRET` in production (falls back to `JWT_SECRET`). Tokens are never returned to the browser.
- Connections are per user. Another user cannot read, use or delete them.
- Base URLs must be http(s), cannot embed credentials, and cloud-metadata addresses are blocked. Private hosts are allowed because on-prem tools live there.
- Use least-privilege tokens: *Work Items: Read* for the test tool; *Code: Read & Write* (or GitHub `repo`) for the repo.
- Generated code is a draft. Always review the PR before merging.

## Adding a provider

Drop one file into `backend/src/integrations/testManagement/` or `backend/src/integrations/repos/`. It is discovered automatically and the UI form is built from `fields`.

```js
module.exports = {
  id: 'jira-xray',
  kind: 'test-management',          // or 'repo'
  label: 'Jira Xray',
  description: 'Xray test cases from Jira',
  secretLabel: 'API token',
  fields: [{ key: 'baseUrl', label: 'Jira URL', type: 'url', required: true }],
  create({ config, secret }) {
    return {
      async test() { return { ok: true, message: 'Connected' } },
      async fetchCase(id) { return normalizeCase({ id, title, steps: [{ action, expected }] }) },
    }
  },
}
```

Repo providers instead return: `test()`, `defaultBranch()`, `listFiles({branch})`, `getFile(path,branch)`, `exists(path,branch)`, `createBranch(new,from)`, `pushFiles({branch,files,message,baseBranch})`, `createPullRequest({sourceBranch,targetBranch,title,description,draft})`.
Use `request()` from `integrations/http.js` so retries and sign-in-page detection come for free. `__tests__/caseImport.test.js` checks that every provider matches the contract.

## API

All routes need a Bearer token.

| Route | Purpose |
|---|---|
| `GET /api/integrations/providers` | provider catalogue and form fields |
| `GET/POST /api/integrations` | list / save a connection |
| `POST /api/integrations/:id/test` | check a saved connection |
| `DELETE /api/integrations/:id` | remove it |
| `POST /api/case-import/fetch` | fetch cases by ID (or `provider:"manual"` + `manualCases`) |
| `POST /api/case-import/conventions` | learn repo conventions |
| `POST /api/case-import/generate` | generate scripts |
| `POST /api/case-import/pull-request` | branch + commit + PR (`confirm:true` required) |

Generation uses the normal LLM chain (`LLM_PROVIDER`, `LLM_FALLBACKS`), so it needs a working model. See [CORPORATE-NETWORKS.md](CORPORATE-NETWORKS.md) if your network blocks one.
