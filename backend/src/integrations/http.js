'use strict'
/** Small axios wrapper shared by every integration: timeouts, retries, safe errors. */
const axios = require('axios')
const { redact } = require('./security')

class IntegrationError extends Error {
  constructor(message, { status, code } = {}) {
    super(message)
    this.name = 'IntegrationError'
    this.status = status
    this.code = code
  }
}

const looksLikeHtml = (data, headers) =>
  /text\/html/i.test(headers?.['content-type'] || '') ||
  (typeof data === 'string' && /^\s*<(!doctype|html)/i.test(data))

/**
 * request({ method, url, headers, params, data, secret })
 * - retries 429/5xx and network resets (2x, backoff)
 * - turns "HTML sign-in page" / 203 responses into a clear auth error
 *   (Azure DevOps answers 203 + HTML for a bad token; proxies answer 503 + HTML)
 */
async function request({ method = 'GET', url, headers = {}, params, data, secret, timeout = 30000, responseType, retries = 2 }) {
  let lastErr
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await axios.request({
        method, url, headers, params, data, timeout, responseType,
        maxContentLength: 10 * 1024 * 1024, maxBodyLength: 10 * 1024 * 1024,
        validateStatus: () => true,
      })
      if (res.status === 203 || (res.status < 400 && looksLikeHtml(res.data, res.headers) && responseType !== 'text')) {
        throw new IntegrationError('The server returned a sign-in page instead of data. Check the URL and that the token is valid and has the needed scopes.', { status: 401, code: 'AUTH' })
      }
      if (res.status === 401 || res.status === 403) {
        throw new IntegrationError(`Access denied (${res.status}). Check the token and its permissions.`, { status: res.status, code: 'AUTH' })
      }
      if (res.status === 404) throw new IntegrationError('Not found (404). Check the URL, project/repository name and the ID.', { status: 404, code: 'NOT_FOUND' })
      if (looksLikeHtml(res.data, res.headers) && res.status >= 400) {
        throw new IntegrationError(`The server returned an HTML error page (${res.status}). A proxy or firewall may be blocking this host.`, { status: res.status, code: 'BLOCKED' })
      }
      if ((res.status === 429 || res.status >= 500) && attempt < retries) {
        await new Promise(r => setTimeout(r, 500 * (attempt + 1)))
        continue
      }
      if (res.status >= 400) {
        const detail = typeof res.data === 'string' ? res.data : (res.data?.message || res.data?.error || JSON.stringify(res.data || {}))
        throw new IntegrationError(`Request failed (${res.status}): ${redact(String(detail).slice(0, 300), secret)}`, { status: res.status })
      }
      return res
    } catch (e) {
      lastErr = e
      if (e instanceof IntegrationError) throw e
      const transient = ['ECONNRESET', 'ETIMEDOUT', 'ECONNABORTED', 'EAI_AGAIN'].includes(e.code)
      if (transient && attempt < retries) { await new Promise(r => setTimeout(r, 500 * (attempt + 1))); continue }
      const tls = /certificate|SSL|self.signed/i.test(e.message)
      throw new IntegrationError(
        tls
          ? 'TLS certificate problem. If your network inspects HTTPS, trust your company root CA (see docs/CORPORATE-NETWORKS.md).'
          : `Could not reach the server: ${redact(e.code || e.message, secret)}`,
        { code: e.code || 'NETWORK' },
      )
    }
  }
  throw lastErr
}

module.exports = { request, IntegrationError }
