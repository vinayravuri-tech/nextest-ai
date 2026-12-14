'use strict'

describe('aiService provider configuration', () => {
  const saved = { ...process.env }
  afterEach(() => {
    process.env = { ...saved }
    jest.resetModules()
  })

  function load(env) {
    Object.assign(process.env, env)
    jest.resetModules()
    return require('../services/aiService')
  }

  test('exports the generation entry points', () => {
    const svc = load({ LLM_PROVIDER: 'ollama' })
    expect(typeof svc.generateScenarios).toBe('function')
    expect(typeof svc.generateScripts).toBe('function')
    expect(typeof svc.healSelector).toBe('function')
  })

  test('ollama needs no key and is configured', () => {
    const cfg = load({ LLM_PROVIDER: 'ollama' }).getLLMRuntimeConfig()
    expect(cfg.provider).toBe('ollama')
    expect(cfg.isConfigured).toBe(true)
  })

  test('anthropic is not configured without a key, and is with one', () => {
    delete process.env.LLM_API_KEY
    expect(load({ LLM_PROVIDER: 'anthropic', LLM_API_KEY: '' }).getLLMRuntimeConfig().isConfigured).toBe(false)
    const cfg = load({ LLM_PROVIDER: 'anthropic', LLM_API_KEY: 'test-key' }).getLLMRuntimeConfig()
    expect(cfg.isConfigured).toBe(true)
    expect(cfg.defaults.anthropicModel).toMatch(/^claude-/)
  })

  test('huggingface (default) needs a token', () => {
    expect(load({ LLM_PROVIDER: 'huggingface', HF_TOKEN: '' }).getLLMRuntimeConfig().isConfigured).toBe(false)
    expect(load({ LLM_PROVIDER: 'huggingface', HF_TOKEN: 'hf_test' }).getLLMRuntimeConfig().isConfigured).toBe(true)
  })
})
