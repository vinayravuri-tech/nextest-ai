import { create } from 'zustand'

export type ProjectStatus = 'idle' | 'analyzing' | 'generating' | 'executing' | 'done' | 'error'
export type Framework =
  | 'playwright'
  | 'python-playwright'
  | 'python-selenium'
  | 'java-selenium'
  | 'java-playwright'

export interface TestResult {
  id: string; name: string; status: 'pass' | 'fail' | 'skip' | 'running'
  duration: number; error?: string; screenshot?: string
  steps: string[]; type: 'functional' | 'negative' | 'boundary' | 'ui' | 'api'
}

export interface TestSuite {
  id: string; name: string; framework: Framework; tests: TestResult[]
  createdAt: string; duration?: number; status: 'pending' | 'running' | 'completed' | 'failed'
}

export interface Project {
  id: string; name: string; targetUrl: string
  repoUrl?: string; repoBranch?: string; framework: Framework
  status: ProjectStatus; requirement?: string
  suites: TestSuite[]; createdAt: string; updatedAt: string
  pagesDiscovered?: number; elementsFound?: number; codbaseFiles?: number
}

export interface PipelineLog {
  timestamp: string; phase: string; message: string
  level: 'info' | 'success' | 'error' | 'warn'
}

// ── New: PentAGI-inspired agent state ─────────────────────────────────────────
export interface AgentState {
  type: string        // explorer | analyst | generator | executor | orchestrator | memorist
  status: string      // running | done | idle
}

interface ProjectStore {
  projects: Project[]
  activeProject: Project | null
  pipelineLogs: PipelineLog[]
  currentPhase: number
  isRunning: boolean

  // New agent state (PentAGI pattern)
  activeAgent: string | null
  agentStatuses: Record<string, string>   // agent → status
  scenarioCount: number

  // Existing actions
  setProjects:      (projects: Project[]) => void
  setActiveProject: (project: Project | null) => void
  addProject:       (project: Project) => void
  updateProject:    (id: string, updates: Partial<Project>) => void
  deleteProject:    (id: string) => void
  addLog:           (log: PipelineLog) => void
  clearLogs:        () => void
  setCurrentPhase:  (phase: number) => void
  setIsRunning:     (running: boolean) => void

  // New agent actions
  setActiveAgent:   (agent: string | null) => void
  setAgentStatus:   (agent: string, status: string) => void
  addScenarioCount: (count: number) => void
  resetAgents:      () => void
}

export const useProjectStore = create<ProjectStore>((set) => ({
  projects: [], activeProject: null, pipelineLogs: [],
  currentPhase: -1, isRunning: false,

  // New state
  activeAgent: null, agentStatuses: {}, scenarioCount: 0,

  // Existing actions
  setProjects:      (projects) => set({ projects }),
  setActiveProject: (project) => set({ activeProject: project }),
  addProject:       (project) => set((s) => ({ projects: [project, ...s.projects] })),
  updateProject:    (id, updates) => set((s) => ({
    projects: s.projects.map((p) => p.id === id ? { ...p, ...updates } : p),
    activeProject: s.activeProject?.id === id ? { ...s.activeProject, ...updates } : s.activeProject,
  })),
  deleteProject:    (id) => set((s) => ({
    projects: s.projects.filter((p) => p.id !== id),
    activeProject: s.activeProject?.id === id ? null : s.activeProject,
  })),
  addLog:          (log) => set((s) => ({ pipelineLogs: [...s.pipelineLogs, log] })),
  clearLogs:       () => set({ pipelineLogs: [] }),
  setCurrentPhase: (phase) => set({ currentPhase: phase }),
  setIsRunning:    (running) => set({ isRunning: running }),

  // New agent actions
  setActiveAgent:   (agent) => set({ activeAgent: agent }),
  setAgentStatus:   (agent, status) => set((s) => ({ agentStatuses: { ...s.agentStatuses, [agent]: status } })),
  addScenarioCount: (count) => set({ scenarioCount: count }),
  resetAgents:      () => set({ activeAgent: null, agentStatuses: {}, scenarioCount: 0 }),
}))
