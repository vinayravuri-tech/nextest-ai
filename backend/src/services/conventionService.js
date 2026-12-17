'use strict'
/** Learns how an existing automation repo is organised so generated scripts match it. */

const IGNORED = /(^|\/)(node_modules|target|build|dist|out|\.git|\.idea|\.vscode|venv|\.venv|__pycache__|bin|obj|test-output|reports?)\//i
const CODE = /\.(java|ts|js|py|cs)$/i
const TEST_HINT = /(^|\/)(tests?|specs?|testcases?|e2e|__tests__)(\/|$)|(Test|Tests|Spec|IT)\.(java|ts|js|cs)$|\.(spec|test)\.(ts|js)$|(^|\/)test_[^/]+\.py$/i
const PAGE_HINT = /(^|\/)(pages?|pageobjects?|page_objects?|screens?)(\/|$)|Page\.(java|ts|js|cs)$/i
const MAX_SAMPLE = 6000

const dirOf = (p) => p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : ''
const mode = (arr) => {
  const c = new Map()
  for (const a of arr) c.set(a, (c.get(a) || 0) + 1)
  return [...c.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || ''
}
const trunc = (s) => s.length > MAX_SAMPLE ? s.slice(0, MAX_SAMPLE) + '\n// ... truncated' : s

function detectLanguage(files) {
  const n = {}
  for (const f of files) { const e = f.path.split('.').pop().toLowerCase(); n[e] = (n[e] || 0) + 1 }
  const best = Object.entries({ java: n.java || 0, typescript: n.ts || 0, javascript: n.js || 0, python: n.py || 0, csharp: n.cs || 0 }).sort((a, b) => b[1] - a[1])[0]
  return best[1] ? best[0] : 'unknown'
}

function detectFramework(language, text) {
  const t = text || ''
  if (language === 'java') {
    const runner = /org\.testng/.test(t) ? 'TestNG' : /org\.junit\.jupiter/.test(t) ? 'JUnit5' : /org\.junit/.test(t) ? 'JUnit4' : 'JUnit'
    const driver = /com\.microsoft\.playwright/.test(t) ? 'Playwright' : /org\.openqa\.selenium/.test(t) ? 'Selenium' : ''
    return [driver, runner].filter(Boolean).join(' + ')
  }
  if (language === 'typescript' || language === 'javascript') {
    if (/@playwright\/test/.test(t)) return 'Playwright Test'
    if (/cy\.|cypress/.test(t)) return 'Cypress'
    if (/webdriverio|\$\(['"`]/.test(t)) return 'WebdriverIO'
    return 'Jest/Mocha'
  }
  if (language === 'python') return /playwright/.test(t) ? 'pytest + Playwright' : /selenium/.test(t) ? 'pytest + Selenium' : 'pytest'
  if (language === 'csharp') return /NUnit/.test(t) ? 'NUnit' : /Xunit/.test(t) ? 'xUnit' : 'MSTest'
  return ''
}

async function learnConventions(repo, { branch } = {}) {
  const useBranch = branch || await repo.defaultBranch()
  const all = (await repo.listFiles({ branch: useBranch })).filter(f => !IGNORED.test(f.path + '/') && CODE.test(f.path))
  if (!all.length) throw Object.assign(new Error(`No source files found on branch "${useBranch}"`), { status: 422 })

  const language = detectLanguage(all)
  const ext = { java: 'java', typescript: 'ts', javascript: 'js', python: 'py', csharp: 'cs' }[language]
  const code = all.filter(f => f.path.toLowerCase().endsWith('.' + ext))
  const tests = code.filter(f => TEST_HINT.test(f.path))
  const pages = code.filter(f => PAGE_HINT.test(f.path) && !TEST_HINT.test(f.path))
  const testDir = mode(tests.map(f => dirOf(f.path)))
  const pageDir = mode(pages.map(f => dirOf(f.path)))

  const pick = (list, dir, n) => list.filter(f => dirOf(f.path) === dir).sort((a, b) => (a.size || 0) - (b.size || 0)).slice(0, n)
  const picks = [...pick(tests, testDir, 3).map(f => ({ ...f, role: 'test' })), ...pick(pages, pageDir, 2).map(f => ({ ...f, role: 'page' }))]
  const samples = []
  for (const f of picks) {
    const content = await repo.getFile(f.path, useBranch)
    if (content) samples.push({ path: f.path, role: f.role, bytes: content.length, content: trunc(content) })
  }

  const firstTest = samples.find(s => s.role === 'test')?.content || ''
  const baseClass = (firstTest.match(/class\s+\w+\s+extends\s+(\w+)/) || [])[1] || ''
  if (baseClass) {
    const base = code.find(f => f.path.endsWith(`/${baseClass}.${ext}`) || f.path === `${baseClass}.${ext}`)
    if (base) {
      const content = await repo.getFile(base.path, useBranch)
      if (content) samples.push({ path: base.path, role: 'base', bytes: content.length, content: trunc(content) })
    }
  }
  const pkg = (firstTest.match(/^package\s+([\w.]+);/m) || [])[1] || ''
  const names = tests.map(f => f.path.split('/').pop().replace(/\.\w+$/, ''))
  const fileNaming = language === 'java' || language === 'csharp'
    ? (names.filter(n => /Test$/.test(n)).length >= names.length / 2 ? 'PascalCase + "Test" suffix' : names.some(n => /^Test/.test(n)) ? '"Test" prefix + PascalCase' : 'PascalCase')
    : language === 'python' ? 'test_<name>.py' : '<name>.spec.' + ext

  const framework = detectFramework(language, samples.map(s => s.content).join('\n'))
  const summary = `${language}${framework ? ` / ${framework}` : ''}; tests in "${testDir || '(root)'}"${pageDir ? `, page objects in "${pageDir}"` : ''}${baseClass ? `, extend ${baseClass}` : ''}; files named ${fileNaming}`
  return { framework, language, branch: useBranch, testDir, pageDir, baseClass, packagePrefix: pkg, fileNaming, samples, summary }
}

/** The UI never receives sample contents, only metadata. */
const toPublic = (c) => ({ ...c, samples: c.samples.map(({ path, role, bytes }) => ({ path, role, bytes })) })

module.exports = { learnConventions, toPublic }
