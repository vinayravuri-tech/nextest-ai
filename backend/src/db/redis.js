'use strict'
const { createClient } = require('redis')
const logger = require('../utils/logger')

let client = null

async function initRedis() {
  client = createClient({ url: process.env.REDIS_URL || 'redis://localhost:6379' })
  client.on('error', (err) => logger.error('Redis error:', err))
  await client.connect()
  return client
}

function getRedis() {
  if (!client) throw new Error('Redis not initialized')
  return client
}

async function set(key, value, ttlSeconds = null) {
  const redis = getRedis()
  const v = typeof value === 'object' ? JSON.stringify(value) : value
  if (ttlSeconds) return redis.setEx(key, ttlSeconds, v)
  return redis.set(key, v)
}

async function get(key) {
  const redis = getRedis()
  const v = await redis.get(key)
  if (!v) return null
  try { return JSON.parse(v) } catch { return v }
}

async function del(key) {
  return getRedis().del(key)
}

async function publish(channel, message) {
  return getRedis().publish(channel, JSON.stringify(message))
}

module.exports = { initRedis, getRedis, set, get, del, publish }
