'use strict'
jest.mock('axios')

describe('LLM fallback chain', () => {
  const saved = { ...process.env }
  let axios

  function load(env) {
    process.env = { ...saved, ...env }
    jest.resetModules()
    jest.doMock('axios')
    axios = require('axios')
    return require('../services/aiService')
  }
  afterEach(() => { process.env = { ...saved } })

  test('falls back to Claude when the primary provider fails', async () => {
    const svc = load({ LLM_PROVIDER: 'ollama', LLM_FALLBACKS: 'anthropic', ANTHROPIC_API_KEY: 'test-key' })
    axios.post.mockImplementation(async (url) => {
      if (url.includes('/api/chat')) throw new Error('ollama down')
      return { data: { content: [{ text: 'from-claude' }] } }
    })
    await expect(svc.callLLM('sys', [{ role: 'user', content: 'hi' }])).resolves.toBe('from-claude')
    const claudeCall = axios.post.mock.calls.find(([u]) => u.includes('/v1/messages'))
    expect(claudeCall[0]).toBe('https://api.anthropic.com/v1/messages')
    expect(claudeCall[2].headers['x-api-key']).toBe('test-key')
  })

  test('uses an enterprise gateway URL and bearer token when configured', async () => {
    const svc = load({
      LLM_PROVIDER: 'ollama', LLM_FALLBACKS: 'anthropic',
      ANTHROPIC_BASE_URL: 'https://llm-gateway.example.test/', ANTHROPIC_AUTH_TOKEN: 'gw-token',
    })
    axios.post.mockImplementation(async (url) => {
      if (url.includes('/api/chat')) throw new Error('ollama down')
      return { data: { content: [{ text: 'ok' }] } }
    })
    await svc.callLLM('sys', [{ role: 'user', content: 'hi' }])
    const [url, , cfg] = axios.post.mock.calls.find(([u]) => u.includes('/v1/messages'))
    expect(url).toBe('https://llm-gateway.example.test/v1/messages')
    expect(cfg.headers.Authorization).toBe('Bearer gw-token')
    expect(cfg.headers['x-api-key']).toBeUndefined()
  })

  test('skips an unconfigured fallback and rethrows the primary error', async () => {
    const svc = load({ LLM_PROVIDER: 'ollama', LLM_FALLBACKS: 'anthropic', ANTHROPIC_API_KEY: '', ANTHROPIC_AUTH_TOKEN: '' })
    axios.post.mockRejectedValue(new Error('ollama down'))
    await expect(svc.callLLM('sys', [{ role: 'user', content: 'hi' }])).rejects.toThrow('ollama down')
    expect(axios.post.mock.calls.some(([u]) => u.includes('/v1/messages'))).toBe(false)
  })

  test('the primary provider answers when healthy and no fallback is called', async () => {
    const svc = load({ LLM_PROVIDER: 'ollama', LLM_FALLBACKS: 'anthropic', ANTHROPIC_API_KEY: 'test-key' })
    axios.post.mockResolvedValue({ data: { message: { content: 'from-primary' } } })
    await expect(svc.callLLM('sys', [{ role: 'user', content: 'hi' }])).resolves.toBe('from-primary')
    expect(axios.post).toHaveBeenCalledTimes(1)
  })
})
