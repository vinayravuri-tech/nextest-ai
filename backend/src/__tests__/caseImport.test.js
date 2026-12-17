'use strict'
process.env.JWT_SECRET = 'test-secret'

jest.mock('../services/aiService', () => ({ callLLM: jest.fn() }))
jest.mock('../db/connection', () => ({ query: jest.fn() }))
jest.mock('../integrations/http', () => {
  const actual = jest.requireActual('../integrations/http')
  return { ...actual, request: jest.fn() }
})

const http = require('../integrations/http')
const { callLLM } = require('../services/aiService')
const { encryptSecret, decryptSecret, validateBaseUrl } = require('../integrations/security')
const { listProviders, getProvider, createClient } = require('../integrations/registry')
const { _internal: ado } = require('../integrations/testManagement/azureDevOps')
const { learnConventions, toPublic } = require('../services/conventionService')
const scripts = require('../services/caseScriptService')

describe('secrets and URLs', () => {
  test('encrypt/decrypt round trip, ciphertext differs', () => {
    const c = encryptSecret('pat-123')
    expect(c).not.toContain('pat-123')
    expect(decryptSecret(c)).toBe('pat-123')
    expect(encryptSecret('pat-123')).not.toBe(c)
  })
  test('validateBaseUrl', () => {
    expect(validateBaseUrl('https://dev.azure.com/org/', 'x')).toBe('https://dev.azure.com/org')
    expect(() => validateBaseUrl('ftp://x', 'x')).toThrow()
    expect(() => validateBaseUrl('http://169.254.169.254', 'x')).toThrow()
    expect(() => validateBaseUrl('https://user:pw@host', 'x')).toThrow()
  })
})

describe('provider registry', () => {
  test('every provider conforms to the contract', () => {
    const list = listProviders()
    expect(list.length).toBeGreaterThanOrEqual(6)
    for (const p of list) {
      expect(['test-management', 'repo']).toContain(p.kind)
      expect(Array.isArray(p.fields)).toBe(true)
      for (const f of p.fields) expect(f).toEqual(expect.objectContaining({ key: expect.any(String), label: expect.any(String) }))
    }
    expect(list.some(p => p.kind === 'repo' && p.id === 'github')).toBe(true)
  })
  test('required fields enforced', () => {
    expect(() => createClient('repo', 'github', { config: {}, secret: 'x' })).toThrow(/required/)
  })
})

describe('Azure DevOps test cases', () => {
  test('parses steps XML', () => {
    const xml = '<steps id="0"><step id="2" type="ValidateStep"><parameterizedString isformatted="true">&lt;DIV&gt;Open &lt;b&gt;login&lt;/b&gt;&lt;/DIV&gt;</parameterizedString><parameterizedString isformatted="true">&lt;P&gt;Page loads&lt;/P&gt;</parameterizedString></step></steps>'
    expect(ado.parseSteps(xml)).toEqual([{ n: 1, action: 'Open login', expected: 'Page loads' }])
  })
  test('fetchCase uses PAT basic auth and rejects other work item types', async () => {
    const client = createClient('test-management', 'azure-devops', { config: { baseUrl: 'https://tfs.example.com/tfs/Col', project: 'P' }, secret: 'tok' })
    http.request.mockResolvedValueOnce({ data: { id: 7, fields: { 'System.WorkItemType': 'Bug', 'System.Title': 't' } } })
    await expect(client.fetchCase('7')).rejects.toThrow(/Test Case/i)
    const call = http.request.mock.calls[0][0]
    expect(call.url).toContain('https://tfs.example.com/tfs/Col/P/_apis/wit/workitems/7')
    expect(call.headers.Authorization).toBe(`Basic ${Buffer.from(':tok').toString('base64')}`)
  })
})

function fakeRepo(files) {
  return {
    defaultBranch: async () => 'main',
    listFiles: async () => Object.keys(files).map(path => ({ path, size: files[path].length })),
    getFile: async (p) => files[p] ?? null,
    exists: async (p) => p in files,
  }
}
const javaFiles = {
  'src/test/java/com/acme/tests/LoginTest.java': 'package com.acme.tests;\nimport org.testng.annotations.Test;\nimport org.openqa.selenium.By;\npublic class LoginTest extends BaseTest {\n @Test public void login(){}\n}',
  'src/test/java/com/acme/tests/CartTest.java': 'package com.acme.tests;\nimport org.testng.annotations.Test;\npublic class CartTest extends BaseTest { }',
  'src/main/java/com/acme/pages/LoginPage.java': 'package com.acme.pages;\npublic class LoginPage {}',
  'src/test/java/com/acme/BaseTest.java': 'package com.acme;\npublic class BaseTest {}',
  'node_modules/x/Foo.java': 'class Foo {}',
}

describe('convention learning', () => {
  test('detects java/selenium/testng layout', async () => {
    const c = await learnConventions(fakeRepo(javaFiles))
    expect(c.language).toBe('java')
    expect(c.framework).toBe('Selenium + TestNG')
    expect(c.testDir).toBe('src/test/java/com/acme/tests')
    expect(c.pageDir).toBe('src/main/java/com/acme/pages')
    expect(c.baseClass).toBe('BaseTest')
    expect(c.packagePrefix).toBe('com.acme.tests')
    expect(c.samples.some(s => s.path.includes('node_modules'))).toBe(false)
  })
  test('public view hides sample contents', async () => {
    const pub = toPublic(await learnConventions(fakeRepo(javaFiles)))
    for (const s of pub.samples) expect(s.content).toBeUndefined()
  })
  test('empty repo errors', async () => {
    await expect(learnConventions(fakeRepo({ 'README.md': 'x' }))).rejects.toThrow(/No source files/)
  })
})

describe('script generation', () => {
  const kase = { id: '101', title: 'Login works', priority: 1, module: 'Auth', description: '', url: '', steps: [{ n: 1, action: 'Open', expected: 'Shown' }] }
  test('fixes class name/path, avoids collisions, isolates failures', async () => {
    const repo = fakeRepo(javaFiles)
    const conv = await learnConventions(repo)
    callLLM.mockResolvedValueOnce('```java\npublic class Whatever extends BaseTest { /* TODO locator */ }\n```').mockRejectedValueOnce(new Error('LLM down'))
    const out = await scripts.generate([kase, { ...kase, id: '102' }], conv, repo, 1)
    expect(out[0].status).toBe('ok')
    expect(out[0].path).toMatch(/^src\/test\/java\/com\/acme\/tests\/TC101LoginWorks.*\.java$/)
    expect(out[0].content).toMatch(/public class TC101LoginWorks\w*/)
    expect(out[0].content).toMatch(/^package com\.acme\.tests;/m)
    expect(out[0].warnings.join()).toMatch(/TODO/)
    expect(out[1]).toEqual(expect.objectContaining({ status: 'error', error: 'LLM down' }))
  })
})

describe('pull-request route guard', () => {
  const express = require('express')
  const request = require('supertest')
  const jwt = require('jsonwebtoken')
  const app = express().use(express.json()).use('/api/case-import', require('../routes/caseImport'))
  const token = jwt.sign({ id: 'u1' }, 'test-secret')
  const body = { repoConnectionId: '11111111-1111-4111-8111-111111111111', title: 'T', files: [{ path: 'a/B.java', content: 'x' }] }
  const post = (b) => request(app).post('/api/case-import/pull-request').set('Authorization', `Bearer ${token}`).send(b)

  test('requires auth', async () => { expect((await request(app).post('/api/case-import/pull-request').send(body)).status).toBe(401) })
  test('requires confirm:true', async () => {
    expect((await post(body)).status).toBe(400)
    expect((await post({ ...body, confirm: false })).status).toBe(400)
  })
  test('rejects path traversal', async () => {
    const r = await post({ ...body, confirm: true, files: [{ path: '../../etc/x', content: 'x' }] })
    expect(r.status).toBe(400)
    expect(r.body.error).toMatch(/Unsafe/)
  })
})
