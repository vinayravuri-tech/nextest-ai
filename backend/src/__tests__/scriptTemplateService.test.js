'use strict'
const svc = require('../services/scriptTemplateService')

const scenarios = [
  { id: 'TC-1', title: 'User can log in', steps: ['Open login page', 'Submit valid credentials'], expected: 'Dashboard is shown' },
]
const exploration = { baseUrl: 'https://app.example.test' }

describe('ScriptTemplateService (no-LLM fallback)', () => {
  const frameworks = ['playwright', 'python-playwright', 'python-selenium', 'java-selenium', 'java-playwright']

  test.each(frameworks)('%s generates a non-empty file map', (framework) => {
    const files = svc.generate({ framework, explorationResult: exploration, scenarios, caseMap: {} })
    const paths = Object.keys(files)
    expect(paths.length).toBeGreaterThan(0)
    for (const p of paths) {
      expect(typeof files[p]).toBe('string')
      expect(files[p].length).toBeGreaterThan(0)
    }
  })

  test('the target base URL is used in the generated suite', () => {
    const files = svc.generate({ framework: 'playwright', explorationResult: exploration, scenarios, caseMap: {} })
    expect(Object.values(files).join('\n')).toContain('app.example.test')
  })

  test('an unknown framework falls back to playwright', () => {
    const fallback = svc.generate({ framework: 'does-not-exist', explorationResult: exploration, scenarios, caseMap: {} })
    const expected = svc.generate({ framework: 'playwright', explorationResult: exploration, scenarios, caseMap: {} })
    expect(Object.keys(fallback).sort()).toEqual(Object.keys(expected).sort())
  })
})
