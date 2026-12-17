'use strict'
/**
 * Auto-discovers provider modules. To add a tool, drop a file into
 * testManagement/ or repos/ that exports { id, kind, label, description, secretLabel, fields, create }.
 * Nothing else needs to change (see docs/INTEGRATIONS.md).
 */
const fs = require('fs')
const path = require('path')

const DIRS = { 'test-management': 'testManagement', repo: 'repos' }
const cache = {}

function validate(p, file) {
  const need = ['id', 'kind', 'label', 'fields', 'create']
  for (const k of need) if (p[k] === undefined) throw new Error(`Provider ${file} is missing "${k}"`)
  if (!DIRS[p.kind]) throw new Error(`Provider ${file} has unknown kind "${p.kind}"`)
  if (typeof p.create !== 'function' || !Array.isArray(p.fields)) throw new Error(`Provider ${file} has an invalid shape`)
  return p
}

function load(kind) {
  if (cache[kind]) return cache[kind]
  const dir = path.join(__dirname, DIRS[kind])
  const map = new Map()
  for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.js') && x !== 'index.js')) {
    const p = validate(require(path.join(dir, f)), f)
    if (p.kind !== kind) throw new Error(`Provider ${f} is in the wrong folder`)
    if (map.has(p.id)) throw new Error(`Duplicate provider id "${p.id}"`)
    map.set(p.id, p)
  }
  return (cache[kind] = map)
}

const getProvider = (kind, id) => (DIRS[kind] ? load(kind).get(id) : undefined)

function listProviders() {
  return Object.keys(DIRS).flatMap(kind => [...load(kind).values()]).map(p => ({
    id: p.id, kind: p.kind, label: p.label, description: p.description || '',
    fields: p.fields, secretLabel: p.secretLabel || '', noConnection: Boolean(p.noConnection),
  }))
}

function createClient(kind, id, { config, secret }) {
  const p = getProvider(kind, id)
  if (!p) throw new Error(`Unknown ${kind} provider "${id}"`)
  for (const f of p.fields) {
    if (f.required && !String(config?.[f.key] ?? '').trim()) throw new Error(`"${f.label}" is required`)
  }
  return p.create({ config: config || {}, secret })
}

module.exports = { listProviders, getProvider, createClient }
