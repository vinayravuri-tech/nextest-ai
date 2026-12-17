'use strict'
const db = require('../db/connection')
const { encryptSecret, decryptSecret } = require('../integrations/security')
const { getProvider, createClient } = require('../integrations/registry')

const toPublic = (r) => ({
  id: r.id, kind: r.kind, provider: r.provider, name: r.name, config: r.config || {},
  hasSecret: Boolean(r.secret_enc), createdAt: r.created_at,
})

async function list(userId) {
  const { rows } = await db.query('SELECT * FROM integrations WHERE user_id=$1 ORDER BY created_at DESC', [userId])
  return rows.map(toPublic)
}

async function create(userId, { kind, provider, name, config = {}, secret }) {
  const p = getProvider(kind, provider)
  if (!p) throw Object.assign(new Error(`Unknown ${kind} provider "${provider}"`), { status: 400 })
  // Keep only declared fields so arbitrary data is never stored.
  const clean = {}
  for (const f of p.fields) if (config[f.key] !== undefined && config[f.key] !== '') clean[f.key] = String(config[f.key]).trim()
  if (!p.noConnection && !secret) throw Object.assign(new Error(`${p.secretLabel || 'A token'} is required`), { status: 400 })
  try { createClient(kind, provider, { config: clean, secret }) } catch (e) { throw Object.assign(e, { status: 400 }) }
  const { rows } = await db.query(
    'INSERT INTO integrations (user_id, kind, provider, name, config, secret_enc) VALUES ($1,$2,$3,$4,$5,$6) RETURNING *',
    [userId, kind, provider, name, JSON.stringify(clean), secret ? encryptSecret(secret) : null])
  return toPublic(rows[0])
}

async function remove(userId, id) {
  const { rowCount } = await db.query('DELETE FROM integrations WHERE id=$1 AND user_id=$2', [id, userId])
  return rowCount > 0
}

/** Returns a ready client for a saved connection owned by userId. */
async function getClient(userId, id, expectedKind) {
  const { rows } = await db.query('SELECT * FROM integrations WHERE id=$1 AND user_id=$2', [id, userId])
  const r = rows[0]
  if (!r) throw Object.assign(new Error('Connection not found'), { status: 404 })
  if (expectedKind && r.kind !== expectedKind) throw Object.assign(new Error(`Connection is not a ${expectedKind} connection`), { status: 400 })
  const secret = r.secret_enc ? decryptSecret(r.secret_enc) : undefined
  return createClient(r.kind, r.provider, { config: r.config || {}, secret })
}

module.exports = { list, create, remove, getClient }
