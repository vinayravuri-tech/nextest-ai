-- Migration: Add tables for enhanced AI features
-- Visual Regression, Requirement Analysis, Self-Healing

-- Visual Baselines Table
CREATE TABLE IF NOT EXISTS visual_baselines (
  id SERIAL PRIMARY KEY,
  test_id VARCHAR(255) UNIQUE NOT NULL,
  baseline_path TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW()
);

-- Visual Test Results Table
CREATE TABLE IF NOT EXISTS visual_test_results (
  id SERIAL PRIMARY KEY,
  test_id VARCHAR(255) NOT NULL,
  diff_percentage DECIMAL(5,2),
  diff_pixels INTEGER,
  passed BOOLEAN DEFAULT false,
  ai_analysis JSONB,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Requirement Analyses Table
CREATE TABLE IF NOT EXISTS requirement_analyses (
  id SERIAL PRIMARY KEY,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  requirement_text TEXT NOT NULL,
  analysis_data JSONB NOT NULL,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Selector Healings Table
CREATE TABLE IF NOT EXISTS selector_healings (
  id SERIAL PRIMARY KEY,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  broken_selector TEXT NOT NULL,
  healed_selector TEXT NOT NULL,
  confidence INTEGER DEFAULT 0,
  alternatives JSONB,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Agent Memories Table
CREATE TABLE IF NOT EXISTS agent_memories (
  id SERIAL PRIMARY KEY,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  task_id INTEGER,
  mem_type VARCHAR(50) NOT NULL,
  content TEXT NOT NULL,
  metadata JSONB,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Agent Tasks Table
CREATE TABLE IF NOT EXISTS agent_tasks (
  id SERIAL PRIMARY KEY,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  phase VARCHAR(50) NOT NULL,
  agent_type VARCHAR(50) NOT NULL,
  status VARCHAR(50) DEFAULT 'running',
  output JSONB,
  error TEXT,
  started_at TIMESTAMP DEFAULT NOW(),
  finished_at TIMESTAMP
);

-- Agent Chains Table
CREATE TABLE IF NOT EXISTS agent_chains (
  id SERIAL PRIMARY KEY,
  task_id INTEGER REFERENCES agent_tasks(id) ON DELETE CASCADE,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  role VARCHAR(50) NOT NULL,
  content TEXT NOT NULL,
  tool_name VARCHAR(100),
  is_summary BOOLEAN DEFAULT false,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_visual_baselines_test_id ON visual_baselines(test_id);
CREATE INDEX IF NOT EXISTS idx_visual_test_results_test_id ON visual_test_results(test_id);
CREATE INDEX IF NOT EXISTS idx_requirement_analyses_project_id ON requirement_analyses(project_id);
CREATE INDEX IF NOT EXISTS idx_selector_healings_project_id ON selector_healings(project_id);
CREATE INDEX IF NOT EXISTS idx_agent_memories_project_id ON agent_memories(project_id);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_project_id ON agent_tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_agent_chains_task_id ON agent_chains(task_id);

-- Comments
COMMENT ON TABLE visual_baselines IS 'Stores baseline screenshots for visual regression testing';
COMMENT ON TABLE visual_test_results IS 'Stores results of visual regression tests';
COMMENT ON TABLE requirement_analyses IS 'Stores AI-analyzed test requirements';
COMMENT ON TABLE selector_healings IS 'Stores self-healed selector mappings';
COMMENT ON TABLE agent_memories IS 'Stores agent memory for cross-run recall';
COMMENT ON TABLE agent_tasks IS 'Tracks agent task execution';
COMMENT ON TABLE agent_chains IS 'Stores agent conversation chains';
