'use strict'
/**
 * Secret handling and outbound-URL safety for integrations.
 *
 *  - Secrets (PATs / API tokens) are encrypted at rest with AES-256-GCM.
 *    Key = scrypt(INTEGRATION_SECRET || JWT_SECRET). Set INTEGRATION_SECRET in production.
 *  - Base URLs are validated before the server calls them (http/https only; cloud
 *    metadata addresses are blocked). Private/internal hosts ARE allowed because
 *    on-prem tools (TFS, Jira Data Center, TestRail Server) live there.
 */
const crypto = require('crypto')

const SALT = 'nextest-integrations-v1'

function key() {
  const secret = process.env.INTEGRATION_SECRET || process.env.JWT_SECRET || 'nextest-dev-secret'
  return crypto.scryptSync(secret, SALT, 32)
}

function encryptSecret(plain) {
  if (plain === undefined || plain === null || plain === '') return null
  const iv = crypto.randomBytes(12)
  const cipher = crypto.createCipheriv('aes-256-gcm', key(), iv)
  const enc = Buffer.concat([cipher.update(String(plain), 'utf8'), cipher.final()])
  return ['v1', iv.toString('base64'), cipher.getAuthTag().toString('base64'), enc.toString('base64')].join(':')
}

function decryptSecret(payload) {
  if (!payload) return ''
  const [v, iv, tag, data] = String(payload).split(':')
  if (v !== 'v1' || !iv || !tag || !data) throw new Error('Unreadable stored secret')
  const decipher = crypto.createDecipheriv('aes-256-gcm', key(), Buffer.from(iv, 'base64'))
  decipher.setAuthTag(Buffer.from(tag, 'base64'))
  return Buffer.concat([decipher.update(Buffer.from(data, 'base64')), decipher.final()]).toString('utf8')
}

const BLOCKED_HOSTS = new Set(['169.254.169.254', 'metadata.google.internal', 'metadata', '100.100.100.200'])

/** Returns a normalised base URL (no trailing slash) or throws a user-facing Error. */
function validateBaseUrl(raw, label = 'Base URL') {
  let u
  try { u = new URL(String(raw || '').trim()) } catch { throw new Error(`${label} is not a valid URL`) }
  if (!['http:', 'https:'].includes(u.protocol)) throw new Error(`${label} must start with http:// or https://`)
  const host = u.hostname.toLowerCase()
  if (BLOCKED_HOSTS.has(host) || /^169\.254\./.test(host)) throw new Error(`${label} points at a blocked address`)
  if (u.username || u.password) throw new Error(`${label} must not contain credentials; use the token field`)
  return u.toString().replace(/\/+$/, '')
}

/** Remove anything that looks like a credential from a string before logging / returning it. */
function redact(text, ...secrets) {
  let out = String(text ?? '')
  for (const s of secrets) if (s && String(s).length >= 6) out = out.split(String(s)).join('***')
  return out.replace(/(authorization|x-api-key|private-token)\s*[:=]\s*\S+/gi, '$1: ***')
}

module.exports = { encryptSecret, decryptSecret, validateBaseUrl, redact }
