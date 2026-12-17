'use strict'
const { Pool } = require('pg')
const logger   = require('../utils/logger')

let pool = null

function getPool() {
  if (!pool) {
    pool = new Pool({
      connectionString: process.env.DATABASE_URL,
      max:              20,
      idleTimeoutMillis: 30000,
      connectionTimeoutMillis: 5000,
    })
    pool.on('error', (err) => logger.error('Unexpected DB error', err))
  }
  return pool
}

async function initDb() {
  const p = getPool()
  const client = await p.connect()
  try {
    await client.query('SELECT 1')
    await runMigrations(client)
  } finally {
    client.release()
  }
}

async function runMigrations(client) {
  // Create tables if not exist
  await client.query(`
    CREATE TABLE IF NOT EXISTS users (
      id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      name        VARCHAR(255) NOT NULL,
      email       VARCHAR(255) UNIQUE NOT NULL,
      password    VARCHAR(255) NOT NULL,
      role        VARCHAR(50) DEFAULT 'developer',
      created_at  TIMESTAMPTZ DEFAULT NOW(),
      updated_at  TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS projects (
      id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id          UUID REFERENCES users(id) ON DELETE CASCADE,
      name             VARCHAR(255) NOT NULL,
      target_url       TEXT NOT NULL,
      repo_url         TEXT,
      repo_branch      VARCHAR(255) DEFAULT 'main',
      framework        VARCHAR(50) DEFAULT 'playwright',
      status           VARCHAR(50) DEFAULT 'idle',
      requirement      TEXT,
      page_type        VARCHAR(50),
      pages_discovered INTEGER DEFAULT 0,
      elements_found   INTEGER DEFAULT 0,
      codebase_files   INTEGER DEFAULT 0,
      created_at       TIMESTAMPTZ DEFAULT NOW(),
      updated_at       TIMESTAMPTZ DEFAULT NOW()
    );

    ALTER TABLE projects ADD COLUMN IF NOT EXISTS page_type VARCHAR(50);

    CREATE TABLE IF NOT EXISTS test_suites (
      id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id  UUID REFERENCES projects(id) ON DELETE CASCADE,
      name        VARCHAR(255) NOT NULL,
      framework   VARCHAR(50),
      status      VARCHAR(50) DEFAULT 'pending',
      duration_ms INTEGER,
      created_at  TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS test_cases (
      id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      suite_id    UUID REFERENCES test_suites(id) ON DELETE CASCADE,
      name        VARCHAR(500) NOT NULL,
      status      VARCHAR(50) DEFAULT 'pending',
      duration_ms INTEGER,
      error_msg   TEXT,
      screenshot  TEXT,
      steps       JSONB DEFAULT '[]',
      type        VARCHAR(50) DEFAULT 'functional',
      created_at  TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS codebase_analyses (
      id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id       UUID REFERENCES projects(id) ON DELETE CASCADE,
      total_files      INTEGER DEFAULT 0,
      frameworks       TEXT[],
      languages        TEXT[],
      coverage_pct     INTEGER DEFAULT 0,
      api_endpoints    INTEGER DEFAULT 0,
      components       INTEGER DEFAULT 0,
      user_flows       TEXT[],
      missing_coverage TEXT[],
      analysis_data    JSONB DEFAULT '{}',
      created_at       TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS pipeline_logs (
      id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
      phase      VARCHAR(100),
      message    TEXT,
      level      VARCHAR(20) DEFAULT 'info',
      created_at TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS generated_scripts (
      id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      suite_id   UUID REFERENCES test_suites(id) ON DELETE CASCADE,
      file_path  VARCHAR(500),
      content    TEXT,
      created_at TIMESTAMPTZ DEFAULT NOW()
    );

    -- ── PentAGI-inspired agent tracking tables ──────────────────────────────

    -- Agent execution per pipeline phase
    CREATE TABLE IF NOT EXISTS agent_tasks (
      id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id  UUID REFERENCES projects(id) ON DELETE CASCADE,
      phase       VARCHAR(50) NOT NULL,
      agent_type  VARCHAR(50) NOT NULL,
      status      VARCHAR(50) DEFAULT 'queued',
      input       JSONB DEFAULT '{}',
      output      JSONB DEFAULT '{}',
      error       TEXT,
      iterations  INT DEFAULT 0,
      started_at  TIMESTAMPTZ,
      finished_at TIMESTAMPTZ,
      created_at  TIMESTAMPTZ DEFAULT NOW()
    );

    -- Agent conversation chains (used for chain summarization)
    CREATE TABLE IF NOT EXISTS agent_chains (
      id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      task_id     UUID REFERENCES agent_tasks(id) ON DELETE CASCADE,
      project_id  UUID REFERENCES projects(id) ON DELETE CASCADE,
      role        VARCHAR(20) NOT NULL,
      content     TEXT NOT NULL,
      tool_name   VARCHAR(100),
      is_summary  BOOLEAN DEFAULT FALSE,
      token_count INT DEFAULT 0,
      created_at  TIMESTAMPTZ DEFAULT NOW()
    );

    -- Agent memories (semantic knowledge across pipeline runs)
    CREATE TABLE IF NOT EXISTS agent_memories (
      id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
      task_id    UUID REFERENCES agent_tasks(id) ON DELETE CASCADE,
      mem_type   VARCHAR(50) NOT NULL,
      content    TEXT NOT NULL,
      metadata   JSONB DEFAULT '{}',
      created_at TIMESTAMPTZ DEFAULT NOW()
    );

    -- Selector healing history
    CREATE TABLE IF NOT EXISTS selector_healings (
      id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      project_id       UUID REFERENCES projects(id),
      broken_selector  TEXT NOT NULL,
      healed_selector  TEXT,
      confidence       INT DEFAULT 0,
      alternatives     JSONB DEFAULT '[]',
      auto_applied     BOOLEAN DEFAULT FALSE,
      created_at       TIMESTAMPTZ DEFAULT NOW()
    );

    -- Saved connections to test-management tools and Git hosts (secrets encrypted)
    CREATE TABLE IF NOT EXISTS integrations (
      id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id    TEXT NOT NULL,
      kind       VARCHAR(30) NOT NULL,
      provider   VARCHAR(60) NOT NULL,
      name       VARCHAR(120) NOT NULL,
      config     JSONB DEFAULT '{}',
      secret_enc TEXT,
      created_at TIMESTAMPTZ DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_integrations_user ON integrations(user_id);

    CREATE INDEX IF NOT EXISTS idx_agent_tasks_project ON agent_tasks(project_id);
    CREATE INDEX IF NOT EXISTS idx_agent_chains_task   ON agent_chains(task_id);
    CREATE INDEX IF NOT EXISTS idx_memories_project    ON agent_memories(project_id);
    CREATE INDEX IF NOT EXISTS idx_memories_type       ON agent_memories(mem_type);
  `)
  logger.info('✅ Database migrations applied')
}

async function query(text, params) {
  const start  = Date.now()
  const result = await getPool().query(text, params)
  const dur    = Date.now() - start
  if (dur > 1000) logger.warn(`Slow query (${dur}ms): ${text.slice(0, 100)}`)
  return result
}

async function getClient() {
  return getPool().connect()
}

module.exports = { initDb, query, getClient }
