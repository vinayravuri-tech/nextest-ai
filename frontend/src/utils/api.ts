import axios from 'axios'
import { useAuthStore } from '../store/authStore'

// In Docker/production: nginx proxies /api → backend (same origin, no CORS)
// In dev: Vite proxies /api → localhost:3001
const RAW_BASE_URL = import.meta.env.VITE_API_URL || ''
const BASE_URL = RAW_BASE_URL.endsWith('/api') ? RAW_BASE_URL.slice(0, -4) : RAW_BASE_URL

export const apiClient = axios.create({
  baseURL: `${BASE_URL}/api`,
  // Some operations (login+explore+LLM generation) can take several minutes.
  timeout: 600000,
  headers: { 'Content-Type': 'application/json' },
})

// Request interceptor — attach JWT
apiClient.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Response interceptor — handle 401
apiClient.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      useAuthStore.getState().logout()
      window.location.href = '/login'
    }
    return Promise.reject(err)
  }
)

// ── Projects ─────────────────────────────────────────────────────────────────
export const projectsApi = {
  list:   ()           => apiClient.get('/projects'),
  get:    (id: string) => apiClient.get(`/projects/${id}`),
  create: (data: any)  => apiClient.post('/projects', data),
  update: (id: string, data: any) => apiClient.put(`/projects/${id}`, data),
  delete: (id: string) => apiClient.delete(`/projects/${id}`),
}

// ── Pipeline ──────────────────────────────────────────────────────────────────
export const pipelineApi = {
  run:  (projectId: string, options: any) =>
    apiClient.post(`/pipeline/${projectId}/run`, options),
  stop: (projectId: string) =>
    apiClient.post(`/pipeline/${projectId}/stop`),
  status: (projectId: string) =>
    apiClient.get(`/pipeline/${projectId}/status`),
}

// ── Codebase ──────────────────────────────────────────────────────────────────
export const codebaseApi = {
  upload: (projectId: string, formData: FormData) =>
    apiClient.post(`/codebase/${projectId}/upload`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  analyzeRepo: (projectId: string, repoUrl: string, branch = 'main') =>
    apiClient.post(`/codebase/${projectId}/analyze-repo`, { repoUrl, branch }),
  getAnalysis: (projectId: string) =>
    apiClient.get(`/codebase/${projectId}/analysis`),
  generateContinuation: (projectId: string, filePath: string) =>
    apiClient.post(`/codebase/${projectId}/continuation`, { filePath }),
}

// ── Test Suites ───────────────────────────────────────────────────────────────
export const suitesApi = {
  list:      (projectId: string)               => apiClient.get(`/suites/${projectId}`),
  get:       (suiteId: string)                  => apiClient.get(`/suites/detail/${suiteId}`),
  download:  (suiteId: string)                  => apiClient.get(`/suites/${suiteId}/download`, { responseType: 'blob' }),
  getScript: (suiteId: string, file: string)   => apiClient.get(`/suites/${suiteId}/scripts/${file}`),
}

// ── Reports ───────────────────────────────────────────────────────────────────
export const reportsApi = {
  list:        ()           => apiClient.get('/reports'),
  get:         (id: string) => apiClient.get(`/reports/${id}`),
  downloadHtml:(id: string) => apiClient.get(`/reports/${id}/html`, { responseType: 'blob' }),
  downloadJson:(id: string) => apiClient.get(`/reports/${id}/json`, { responseType: 'blob' }),
}

// ── Auth ──────────────────────────────────────────────────────────────────────
export const authApi = {
  login:    (email: string, password: string) =>
    apiClient.post('/auth/login', { email, password }),
  register: (name: string, email: string, password: string) =>
    apiClient.post('/auth/register', { name, email, password }),
  me:       () => apiClient.get('/auth/me'),
  logout:   () => apiClient.post('/auth/logout'),
}

// ── Enhanced AI Features ──────────────────────────────────────────────────────
export const enhancedAIApi = {
  // Visual Regression
  saveVisualBaseline: (testId: string, screenshotPath: string) =>
    apiClient.post('/visual/baseline', { testId, screenshotPath }),
  runVisualTest: (testId: string, screenshotPath: string, context?: string) =>
    apiClient.post('/visual/test', { testId, screenshotPath, context }),
  getVisualBaseline: (testId: string) =>
    apiClient.get(`/visual/baseline/${testId}`),
  
  // Requirement Analysis
  analyzeRequirement: (requirement: string, projectId?: string) =>
    apiClient.post('/requirements/analyze', { requirement, projectId }),
  extractScenarios: (requirement: string, projectId?: string) =>
    apiClient.post('/requirements/scenarios', { requirement, projectId }),
  assessRisk: (requirement: string) =>
    apiClient.post('/requirements/risk', { requirement }),
  generateAcceptanceCriteria: (requirement: string) =>
    apiClient.post('/requirements/acceptance-criteria', { requirement }),
  
  // Self-Healing Selectors
  healSelector: (projectId: string, brokenSelector: string, domSnapshot: string, elementPurpose: string) =>
    apiClient.post('/selectors/heal', { projectId, brokenSelector, domSnapshot, elementPurpose }),
  getHealingHistory: (projectId: string) =>
    apiClient.get(`/selectors/healings/${projectId}`),
}

// ── Explore (Features 1–4) ────────────────────────────────────────────────────
export const exploreApi = {
  explore: (url: string) => apiClient.post('/explore', { url }),
  generateScripts: (payload: {
    url: string
    auth?: {
      loginUrl?: string
      username?: string
      password?: string
      usernameSelector?: string
      passwordSelector?: string
      submitSelector?: string
    }
    framework: string
    requirement?: string
    scenarios?: any[]
  }) => apiClient.post('/explore/generate-scripts', payload),
  generateScriptsWithFiles: (formData: FormData) =>
    apiClient.post('/explore/generate-scripts-upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 600000,
    }),
}

// ── AI Model / Provider Status ────────────────────────────────────────────────
export const aiApi = {
  status: (opts?: { ping?: boolean }) =>
    apiClient.get(`/ai/status${opts?.ping ? '?ping=true' : ''}`),
}

// ── Integrations & case import ────────────────────────────────────────────────
export interface ProviderField {
  key: string
  label: string
  type: 'text' | 'url' | 'password'
  required: boolean
  placeholder?: string
  help?: string
}

export interface IntegrationProvider {
  id: string
  kind: 'test-management' | 'repo'
  label: string
  description: string
  fields: ProviderField[]
  secretLabel: string
}

export interface Integration {
  id: string
  kind: 'test-management' | 'repo'
  provider: string
  name: string
  config: Record<string, string>
  hasSecret: boolean
  createdAt: string
}

export interface CaseStep {
  n: number
  action: string
  expected: string
}

export interface ImportedCase {
  id: string
  title: string
  priority?: number
  module?: string
  description?: string
  url?: string
  steps: CaseStep[]
}

export interface RepoConventions {
  framework: string
  language: string
  branch: string
  testDir: string
  pageDir: string | null
  baseClass: string | null
  packagePrefix: string | null
  fileNaming: string
  samples: { path: string; role: string; bytes: number }[]
  summary: string
}

export interface GeneratedFile {
  caseId: string
  path: string
  content: string
  language: string
  status: 'ok' | 'error'
  warnings: string[]
  error?: string
}

export interface PullRequestInfo {
  id: number | string
  url: string
  branch: string
  baseBranch: string
  draft: boolean
}

export const integrationsApi = {
  providers: () =>
    apiClient.get<{ success: boolean; providers: IntegrationProvider[] }>('/integrations/providers'),
  list: () =>
    apiClient.get<{ success: boolean; integrations: Integration[] }>('/integrations'),
  create: (data: {
    kind: 'test-management' | 'repo'
    provider: string
    name: string
    config: Record<string, string>
    secret?: string
  }) => apiClient.post<{ success: boolean; integration: Integration }>('/integrations', data),
  test: (id: string) =>
    apiClient.post<{ success: boolean; ok: boolean; message: string }>(`/integrations/${id}/test`),
  remove: (id: string) =>
    apiClient.delete<{ success: boolean }>(`/integrations/${id}`),
}

export const caseImportApi = {
  fetchCases: (payload: {
    connectionId?: string
    provider?: 'manual'
    ids?: string[]
    manualCases?: ImportedCase[]
  }) =>
    apiClient.post<{
      success: boolean
      cases: ImportedCase[]
      errors: { id: string; error: string }[]
    }>('/case-import/fetch', payload),
  conventions: (payload: { repoConnectionId: string; branch?: string }) =>
    apiClient.post<{ success: boolean; conventions: RepoConventions }>('/case-import/conventions', payload),
  generate: (payload: {
    repoConnectionId: string
    branch?: string
    cases: ImportedCase[]
    conventions?: RepoConventions
  }) =>
    apiClient.post<{ success: boolean; conventions: RepoConventions; files: GeneratedFile[] }>(
      '/case-import/generate',
      payload,
    ),
  pullRequest: (payload: {
    repoConnectionId: string
    baseBranch?: string
    branchName?: string
    title: string
    description?: string
    draft?: boolean
    files: { path: string; content: string }[]
    confirm: true
  }) => apiClient.post<{ success: boolean; pullRequest: PullRequestInfo }>('/case-import/pull-request', payload),
}
