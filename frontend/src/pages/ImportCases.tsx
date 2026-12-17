import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import axios from 'axios'
import toast from 'react-hot-toast'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'
import {
  Plug, ClipboardPaste, Plus, Trash2, CheckCircle2, ChevronDown, ChevronRight, Loader2,
  Download, FolderGit2, Sparkles, Copy, GitPullRequest, ExternalLink, AlertTriangle, X,
} from 'lucide-react'
import clsx from 'clsx'
import {
  integrationsApi, caseImportApi,
} from '../utils/api'
import type {
  Integration, IntegrationProvider, ImportedCase, RepoConventions, GeneratedFile, PullRequestInfo,
} from '../utils/api'

const MANUAL_ID = 'manual'
const MAX_IDS = 50

function errMsg(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const data = e.response?.data as { error?: string } | undefined
    return data?.error ?? e.message
  }
  return e instanceof Error ? e.message : 'Unexpected error'
}

function parseIds(raw: string): { ids: string[]; truncated: boolean } {
  const seen = new Set<string>()
  for (const tok of raw.split(/[\s,;]+/)) {
    const t = tok.trim()
    if (t) seen.add(t)
  }
  const all = Array.from(seen)
  return { ids: all.slice(0, MAX_IDS), truncated: all.length > MAX_IDS }
}

const PRISM_LANG: Record<string, string> = {
  java: 'java', python: 'python', py: 'python', typescript: 'typescript', ts: 'typescript',
  javascript: 'javascript', js: 'javascript', csharp: 'csharp', cs: 'csharp', 'c#': 'csharp',
  kotlin: 'kotlin', ruby: 'ruby', go: 'go',
}

function yyyymmdd(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}`
}

function configSummary(i: Integration): string {
  return Object.values(i.config).filter((v) => v).slice(0, 2).join(' · ')
}

// ── Step shell ────────────────────────────────────────────────────────────────
interface StepShellProps {
  n: number
  title: string
  enabled: boolean
  done: boolean
  collapsible?: boolean
  summary?: string
  children: ReactNode
}

function StepShell({ n, title, enabled, done, collapsible = true, summary, children }: StepShellProps) {
  const [override, setOverride] = useState<boolean | null>(null)
  const open = enabled && (collapsible ? (override ?? !done) : true)
  return (
    <section className={clsx('card p-5 transition-opacity', !enabled && 'opacity-40')} aria-disabled={!enabled}>
      <div className="flex items-center gap-3">
        <div
          className={clsx(
            'w-7 h-7 rounded-lg flex items-center justify-center text-xs font-black flex-shrink-0',
            done ? 'bg-emerald-500/20 text-emerald-300' : 'bg-brand-500/20 text-brand-200',
          )}
        >
          {done ? <CheckCircle2 size={14} /> : n}
        </div>
        <div className="flex-1 min-w-0">
          <h2 className="text-xs font-black tracking-[0.15em] text-white uppercase">{title}</h2>
          {!open && done && summary && <p className="text-[11px] text-slate-400 truncate mt-0.5">{summary}</p>}
        </div>
        {enabled && done && collapsible && (
          <button
            type="button"
            className="btn-ghost text-xs py-1.5 px-3 flex items-center gap-1"
            onClick={() => setOverride(!open)}
            aria-expanded={open}
          >
            {open ? 'Collapse' : 'Edit'} {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          </button>
        )}
      </div>
      {open && <div className="mt-4 space-y-4">{children}</div>}
    </section>
  )
}

// ── Connection column ─────────────────────────────────────────────────────────
interface ConnectionColumnProps {
  heading: string
  kind: 'test-management' | 'repo'
  providers: IntegrationProvider[]
  integrations: Integration[]
  selectedId: string | null
  allowManual?: boolean
  onSelect: (id: string | null) => void
  onChanged: () => Promise<void>
}

function ConnectionColumn({
  heading, kind, providers, integrations, selectedId, allowManual, onSelect, onChanged,
}: ConnectionColumnProps) {
  const [adding, setAdding] = useState(false)
  const [providerId, setProviderId] = useState('')
  const [name, setName] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  const secretRef = useRef<HTMLInputElement>(null)
  const [saving, setSaving] = useState(false)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<Record<string, { ok: boolean; message: string }>>({})
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const provider = providers.find((p) => p.id === providerId)
  const mine = integrations.filter((i) => i.kind === kind)
  const uid = `${kind}-conn`

  const openForm = () => {
    setAdding(true)
    setProviderId(providers[0]?.id ?? '')
    setName('')
    setValues({})
  }

  const closeForm = () => {
    if (secretRef.current) secretRef.current.value = ''
    setAdding(false)
  }

  const submit = async () => {
    if (saving || !provider) return
    if (!name.trim()) { toast.error('Connection name is required'); return }
    const missing = provider.fields.find((f) => f.required && !values[f.key]?.trim())
    if (missing) { toast.error(`${missing.label} is required`); return }
    const secret = secretRef.current?.value ?? ''
    setSaving(true)
    try {
      const res = await integrationsApi.create({
        kind, provider: provider.id, name: name.trim(), config: values,
        ...(secret ? { secret } : {}),
      })
      toast.success('Connection saved')
      await onChanged()
      onSelect(res.data.integration.id)
      closeForm()
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      if (secretRef.current) secretRef.current.value = ''
      setSaving(false)
    }
  }

  const test = async (id: string) => {
    if (testingId) return
    setTestingId(id)
    try {
      const res = await integrationsApi.test(id)
      setTestResult((r) => ({ ...r, [id]: { ok: res.data.ok, message: res.data.message } }))
    } catch (e: unknown) {
      setTestResult((r) => ({ ...r, [id]: { ok: false, message: errMsg(e) } }))
    } finally {
      setTestingId(null)
    }
  }

  const remove = async (i: Integration) => {
    if (deletingId) return
    if (!window.confirm(`Delete connection "${i.name}"? This cannot be undone.`)) return
    setDeletingId(i.id)
    try {
      await integrationsApi.remove(i.id)
      if (selectedId === i.id) onSelect(null)
      await onChanged()
      toast.success('Connection deleted')
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="space-y-3">
      <h3 className="text-sm font-bold text-white">{heading}</h3>

      {allowManual && (
        <button
          type="button"
          onClick={() => onSelect(MANUAL_ID)}
          aria-pressed={selectedId === MANUAL_ID}
          className={clsx(
            'w-full text-left p-3 rounded-xl border flex items-center gap-3 transition-colors',
            selectedId === MANUAL_ID ? 'border-brand-400/50 bg-brand-500/10' : 'border-white/10 bg-white/[2%] hover:border-white/20',
          )}
        >
          <ClipboardPaste size={16} className="text-brand-200" />
          <div>
            <div className="text-xs font-bold text-white">Paste cases (JSON)</div>
            <div className="text-[11px] text-slate-500">No tool needed — paste an array of cases.</div>
          </div>
        </button>
      )}

      {mine.map((i) => {
        const tr = testResult[i.id]
        const selected = selectedId === i.id
        return (
          <div
            key={i.id}
            className={clsx(
              'p-3 rounded-xl border transition-colors',
              selected ? 'border-brand-400/50 bg-brand-500/10' : 'border-white/10 bg-white/[2%]',
            )}
          >
            <button
              type="button"
              onClick={() => onSelect(i.id)}
              aria-pressed={selected}
              className="w-full text-left"
            >
              <div className="flex items-center gap-2">
                <Plug size={14} className="text-brand-200 flex-shrink-0" />
                <span className="text-xs font-bold text-white truncate">{i.name}</span>
                <span className="tag ml-auto">{i.provider}</span>
              </div>
              <div className="text-[11px] text-slate-500 truncate mt-1 font-mono">{configSummary(i) || '—'}</div>
            </button>
            <div className="flex items-center gap-2 mt-2">
              <button
                type="button" className="btn-ghost text-[11px] py-1 px-2.5 flex items-center gap-1"
                onClick={() => test(i.id)} disabled={testingId !== null}
              >
                {testingId === i.id && <Loader2 size={11} className="animate-spin" />} Test
              </button>
              <button
                type="button" className="btn-ghost text-[11px] py-1 px-2.5 flex items-center gap-1 hover:text-red-400"
                onClick={() => remove(i)} disabled={deletingId !== null}
              >
                {deletingId === i.id ? <Loader2 size={11} className="animate-spin" /> : <Trash2 size={11} />} Delete
              </button>
              {tr && (
                <span className={clsx('text-[11px] truncate', tr.ok ? 'text-emerald-400' : 'text-red-400')} role="status">
                  {tr.ok ? 'OK' : 'Failed'}: {tr.message}
                </span>
              )}
            </div>
          </div>
        )
      })}

      {!adding && (
        <button
          type="button" className="btn-ghost text-xs py-2 px-3 flex items-center gap-1.5"
          onClick={openForm} disabled={providers.length === 0}
        >
          <Plus size={12} /> Add connection
        </button>
      )}

      {adding && (
        <form
          className="p-3 rounded-xl border border-white/10 bg-white/[3%] space-y-3"
          onSubmit={(e) => { e.preventDefault(); void submit() }}
          autoComplete="off"
        >
          <div>
            <label className="label" htmlFor={`${uid}-provider`}>Provider</label>
            <select
              id={`${uid}-provider`} className="input" value={providerId}
              onChange={(e) => { setProviderId(e.target.value); setValues({}) }}
            >
              {providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
            {provider && <p className="text-[11px] text-slate-500 mt-1">{provider.description}</p>}
          </div>
          <div>
            <label className="label" htmlFor={`${uid}-name`}>Connection name *</label>
            <input id={`${uid}-name`} className="input" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          {provider?.fields.map((f) => (
            <div key={f.key}>
              <label className="label" htmlFor={`${uid}-${f.key}`}>{f.label}{f.required ? ' *' : ''}</label>
              <input
                id={`${uid}-${f.key}`} className="input"
                type={f.type === 'password' ? 'password' : f.type === 'url' ? 'url' : 'text'}
                placeholder={f.placeholder} value={values[f.key] ?? ''}
                onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
              />
              {f.help && <p className="text-[11px] text-slate-500 mt-1">{f.help}</p>}
            </div>
          ))}
          {provider && (
            <div>
              <label className="label" htmlFor={`${uid}-secret`}>{provider.secretLabel}</label>
              <input
                id={`${uid}-secret`} ref={secretRef} className="input" type="password"
                autoComplete="new-password"
              />
            </div>
          )}
          <div className="flex gap-2">
            <button type="submit" className="btn-primary text-xs py-2 px-4 flex items-center gap-1.5" disabled={saving || !provider}>
              {saving && <Loader2 size={12} className="animate-spin" />} Save connection
            </button>
            <button type="button" className="btn-ghost text-xs py-2 px-3" onClick={closeForm} disabled={saving}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  )
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function ImportCases() {
  const [providers, setProviders] = useState<IntegrationProvider[]>([])
  const [integrations, setIntegrations] = useState<Integration[]>([])
  const [loadingInit, setLoadingInit] = useState(true)
  const [tmId, setTmId] = useState<string | null>(null)
  const [repoId, setRepoId] = useState<string | null>(null)

  const [idsText, setIdsText] = useState('')
  const [manualText, setManualText] = useState('')
  const [fetching, setFetching] = useState(false)
  const [cases, setCases] = useState<ImportedCase[]>([])
  const [fetchErrors, setFetchErrors] = useState<{ id: string; error: string }[]>([])
  const [expandedCase, setExpandedCase] = useState<string | null>(null)

  const [branch, setBranch] = useState('main')
  const [learning, setLearning] = useState(false)
  const [conventions, setConventions] = useState<RepoConventions | null>(null)

  const [generating, setGenerating] = useState(false)
  const [files, setFiles] = useState<GeneratedFile[]>([])
  const [included, setIncluded] = useState<Set<string>>(new Set())
  const [selectedPath, setSelectedPath] = useState<string | null>(null)

  const [prBranch, setPrBranch] = useState('')
  const [prTitle, setPrTitle] = useState('')
  const [prDesc, setPrDesc] = useState('')
  const [prDraft, setPrDraft] = useState(true)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [creatingPr, setCreatingPr] = useState(false)
  const [pr, setPr] = useState<PullRequestInfo | null>(null)

  const isManual = tmId === MANUAL_ID
  const parsed = useMemo(() => parseIds(idsText), [idsText])
  const repo = integrations.find((i) => i.id === repoId) ?? null
  const tm = integrations.find((i) => i.id === tmId) ?? null

  const reload = useCallback(async () => {
    const res = await integrationsApi.list()
    setIntegrations(res.data.integrations)
  }, [])

  useEffect(() => {
    let alive = true
    ;(async () => {
      try {
        const [p, i] = await Promise.all([integrationsApi.providers(), integrationsApi.list()])
        if (!alive) return
        setProviders(p.data.providers)
        setIntegrations(i.data.integrations)
      } catch (e: unknown) {
        if (alive) toast.error(errMsg(e))
      } finally {
        if (alive) setLoadingInit(false)
      }
    })()
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!confirmOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !creatingPr) setConfirmOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [confirmOpen, creatingPr])

  const resetFromGenerate = () => { setFiles([]); setIncluded(new Set()); setSelectedPath(null); setPr(null) }
  const resetFromCases = () => { setCases([]); setFetchErrors([]); setExpandedCase(null); resetFromGenerate() }

  const selectTm = (id: string | null) => { setTmId(id); resetFromCases() }
  const selectRepo = (id: string | null) => { setRepoId(id); setConventions(null); resetFromGenerate() }

  const connectionsDone = tmId !== null && repoId !== null
  const casesDone = cases.length > 0
  const convDone = conventions !== null

  const fetchCases = async () => {
    if (fetching || !tmId) return
    setFetching(true)
    try {
      let payload: Parameters<typeof caseImportApi.fetchCases>[0]
      if (isManual) {
        let json: unknown
        try { json = JSON.parse(manualText) } catch { toast.error('Invalid JSON'); return }
        if (!Array.isArray(json) || json.length === 0) { toast.error('Expected a non-empty JSON array of cases'); return }
        payload = { provider: 'manual', manualCases: json as ImportedCase[] }
      } else {
        if (parsed.ids.length === 0) { toast.error('Enter at least one case ID'); return }
        payload = { connectionId: tmId, ids: parsed.ids }
      }
      const res = await caseImportApi.fetchCases(payload)
      setCases(res.data.cases)
      setFetchErrors(res.data.errors ?? [])
      resetFromGenerate()
      if (res.data.cases.length === 0) toast.error('No cases were fetched')
      else toast.success(`Fetched ${res.data.cases.length} case(s)`)
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      setFetching(false)
    }
  }

  const learn = async () => {
    if (learning || !repoId) return
    setLearning(true)
    try {
      const res = await caseImportApi.conventions({ repoConnectionId: repoId, branch: branch.trim() || undefined })
      setConventions(res.data.conventions)
      resetFromGenerate()
      toast.success('Conventions learned')
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      setLearning(false)
    }
  }

  const generate = async () => {
    if (generating || !repoId || !conventions || cases.length === 0) return
    setGenerating(true)
    try {
      const res = await caseImportApi.generate({
        repoConnectionId: repoId, branch: branch.trim() || undefined, cases, conventions,
      })
      const out = res.data.files
      setFiles(out)
      setIncluded(new Set(out.filter((f) => f.status === 'ok').map((f) => f.path)))
      setSelectedPath(out[0]?.path ?? null)
      setPr(null)
      const ids = cases.map((c) => c.id)
      setPrBranch(`nextest/cases-${ids.slice(0, 3).join('-')}-${yyyymmdd(new Date())}`)
      setPrTitle(`Add automated tests for cases ${ids.join(', ')}`)
      setPrDesc(
        `Automated tests for the following cases:\n\n${cases.map((c) => `- ${c.id}: ${c.title}`).join('\n')}\n\nGenerated by NEXTEST AI — please review`,
      )
      toast.success(`Generated ${out.length} file(s)`)
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      setGenerating(false)
    }
  }

  const toggleInclude = (path: string) =>
    setIncluded((s) => {
      const n = new Set(s)
      if (n.has(path)) n.delete(path); else n.add(path)
      return n
    })

  const selectedFile = files.find((f) => f.path === selectedPath) ?? null
  const chosen = files.filter((f) => included.has(f.path) && f.status === 'ok')

  const copyCode = async (f: GeneratedFile) => {
    try {
      await navigator.clipboard.writeText(f.content)
      toast.success('Copied')
    } catch {
      toast.error('Copy failed')
    }
  }

  const createPr = async () => {
    if (creatingPr || !repoId) return
    setCreatingPr(true)
    try {
      const res = await caseImportApi.pullRequest({
        repoConnectionId: repoId,
        baseBranch: branch.trim() || undefined,
        branchName: prBranch.trim() || undefined,
        title: prTitle.trim(),
        description: prDesc,
        draft: prDraft,
        files: chosen.map((f) => ({ path: f.path, content: f.content })),
        confirm: true,
      })
      setPr(res.data.pullRequest)
      setConfirmOpen(false)
      toast.success('Pull request created')
    } catch (e: unknown) {
      toast.error(errMsg(e))
    } finally {
      setCreatingPr(false)
    }
  }

  const tmProviders = providers.filter((p) => p.kind === 'test-management')
  const repoProviders = providers.filter((p) => p.kind === 'repo')
  const canPr = chosen.length > 0 && prTitle.trim().length > 0 && prBranch.trim().length > 0

  return (
    <div className="space-y-6 animate-fade-up max-w-5xl">
      <div>
        <div className="flex items-center gap-3 mb-1">
          <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #8338ec, #00d2ff)' }} />
          <h1 className="font-display text-2xl tracking-[0.1em] text-white">IMPORT CASES</h1>
        </div>
        <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">
          Connect · Fetch cases · Learn repo style · Generate · Pull request
        </p>
      </div>

      {/* 1 Connections */}
      <StepShell
        n={1} title="Connections" enabled done={connectionsDone}
        summary={`${isManual ? 'Pasted JSON' : tm?.name ?? ''} → ${repo?.name ?? ''}`}
      >
        {loadingInit ? (
          <div className="flex items-center gap-2 text-xs text-slate-400"><Loader2 size={14} className="animate-spin" /> Loading…</div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <ConnectionColumn
              heading="Where are your test cases?" kind="test-management" providers={tmProviders}
              integrations={integrations} selectedId={tmId} allowManual onSelect={selectTm} onChanged={reload}
            />
            <ConnectionColumn
              heading="Which repo should get the PR?" kind="repo" providers={repoProviders}
              integrations={integrations} selectedId={repoId} onSelect={selectRepo} onChanged={reload}
            />
          </div>
        )}
      </StepShell>

      {/* 2 Cases */}
      <StepShell
        n={2} title="Case IDs" enabled={connectionsDone} done={casesDone}
        summary={`${cases.length} case(s) fetched`}
      >
        {isManual ? (
          <div>
            <label className="label" htmlFor="manual-json">Cases JSON</label>
            <textarea
              id="manual-json" className="input font-mono text-xs min-h-[160px]" value={manualText}
              onChange={(e) => setManualText(e.target.value)}
              placeholder='[{"id":"101","title":"Login works","steps":[{"n":1,"action":"Open page","expected":"Page loads"}]}]'
            />
          </div>
        ) : (
          <div>
            <label className="label" htmlFor="case-ids">Test case IDs (comma, space or newline separated)</label>
            <textarea
              id="case-ids" className="input font-mono text-xs min-h-[100px]" value={idsText}
              onChange={(e) => setIdsText(e.target.value)} placeholder="12345, 12346 12347"
            />
            <p className="text-[11px] text-slate-500 mt-1">
              {parsed.ids.length} unique ID(s){parsed.truncated ? ` — limited to the first ${MAX_IDS}` : ''}
            </p>
          </div>
        )}
        <button
          type="button" className="btn-primary text-xs py-2 px-4 flex items-center gap-1.5"
          onClick={fetchCases} disabled={fetching || (!isManual && parsed.ids.length === 0) || (isManual && !manualText.trim())}
        >
          {fetching ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} Fetch cases
        </button>

        {fetchErrors.length > 0 && (
          <ul className="p-3 rounded-xl border border-amber-500/20 bg-amber-500/5 space-y-1" aria-label="Fetch errors">
            {fetchErrors.map((e) => (
              <li key={e.id} className="text-[11px] text-amber-300 flex gap-2">
                <AlertTriangle size={12} className="flex-shrink-0 mt-0.5" /> <span><b>{e.id}</b>: {e.error}</span>
              </li>
            ))}
          </ul>
        )}

        {cases.length > 0 && (
          <div className="rounded-xl border border-white/10 divide-y divide-white/5">
            {cases.map((c) => {
              const open = expandedCase === c.id
              return (
                <div key={c.id}>
                  <button
                    type="button" className="w-full flex items-center gap-3 px-3 py-2.5 text-left hover:bg-white/[3%]"
                    onClick={() => setExpandedCase(open ? null : c.id)} aria-expanded={open}
                  >
                    {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                    <span className="font-mono text-xs text-brand-200 w-20 flex-shrink-0">{c.id}</span>
                    <span className="text-xs text-white flex-1 truncate">{c.title}</span>
                    {c.priority !== undefined && <span className="tag">P{c.priority}</span>}
                    <span className="text-[11px] text-slate-500 flex-shrink-0">{c.steps.length} steps</span>
                  </button>
                  {open && (
                    <ol className="px-4 pb-3 space-y-2">
                      {c.steps.map((s) => (
                        <li key={s.n} className="text-[11px] grid grid-cols-[1.5rem_1fr_1fr] gap-2">
                          <span className="text-slate-500">{s.n}.</span>
                          <span className="text-slate-200">{s.action}</span>
                          <span className="text-slate-400">{s.expected}</span>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </StepShell>

      {/* 3 Conventions */}
      <StepShell
        n={3} title="Repo conventions" enabled={connectionsDone && casesDone} done={convDone}
        summary={conventions ? `${conventions.framework} · ${conventions.language} · ${conventions.testDir}` : ''}
      >
        <div className="flex items-end gap-3">
          <div className="flex-1 max-w-xs">
            <label className="label" htmlFor="repo-branch">Branch</label>
            <input id="repo-branch" className="input" value={branch} onChange={(e) => setBranch(e.target.value)} />
          </div>
          <button
            type="button" className="btn-primary text-xs py-2.5 px-4 flex items-center gap-1.5"
            onClick={learn} disabled={learning || !repoId}
          >
            {learning ? <Loader2 size={13} className="animate-spin" /> : <FolderGit2 size={13} />} Learn conventions
          </button>
        </div>
        <p className="text-[11px] text-slate-500">Scripts are generated to match these existing patterns.</p>
        {conventions && (
          <div className="space-y-3">
            <dl className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {([
                ['Framework', conventions.framework], ['Language', conventions.language],
                ['Test dir', conventions.testDir], ['Page dir', conventions.pageDir],
                ['Base class', conventions.baseClass], ['Package prefix', conventions.packagePrefix],
                ['File naming', conventions.fileNaming], ['Branch', conventions.branch],
              ] as [string, string | null][]).map(([k, v]) => (
                <div key={k} className="p-2.5 rounded-lg border border-white/5 bg-white/[2%]">
                  <dt className="text-[9px] tracking-[0.15em] uppercase text-slate-500 font-bold">{k}</dt>
                  <dd className="text-xs text-white font-mono break-all">{v ?? '—'}</dd>
                </div>
              ))}
            </dl>
            {conventions.summary && <p className="text-[11px] text-slate-400">{conventions.summary}</p>}
            {conventions.samples.length > 0 && (
              <div>
                <div className="label">Sample files used</div>
                <ul className="space-y-1">
                  {conventions.samples.map((s) => (
                    <li key={s.path} className="text-[11px] flex gap-2 font-mono">
                      <span className="text-slate-200 truncate">{s.path}</span>
                      <span className="tag">{s.role}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </StepShell>

      {/* 4 Generate */}
      <StepShell
        n={4} title="Generate scripts" enabled={connectionsDone && casesDone && convDone}
        done={files.length > 0} collapsible={false}
      >
        <button
          type="button" className="btn-primary text-xs py-2.5 px-4 flex items-center gap-1.5"
          onClick={generate} disabled={generating || !repoId || !conventions || cases.length === 0}
        >
          {generating ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />} Generate scripts
        </button>
        {files.length > 0 && (
          <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] gap-4">
            <ul className="space-y-2" aria-label="Generated files">
              {files.map((f) => (
                <li
                  key={f.path}
                  className={clsx(
                    'p-2.5 rounded-xl border',
                    selectedPath === f.path ? 'border-brand-400/50 bg-brand-500/10' : 'border-white/10 bg-white/[2%]',
                  )}
                >
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox" id={`inc-${f.path}`} checked={included.has(f.path)}
                      disabled={f.status === 'error'} onChange={() => toggleInclude(f.path)}
                    />
                    <label htmlFor={`inc-${f.path}`} className="sr-only">Include {f.path}</label>
                    <button
                      type="button" className="flex-1 min-w-0 text-left text-[11px] font-mono text-slate-200 truncate"
                      onClick={() => setSelectedPath(f.path)} title={f.path}
                    >
                      {f.path}
                    </button>
                    <span className={clsx('tag', f.status === 'ok' ? 'text-emerald-300' : 'text-red-300')}>
                      {f.status === 'ok' ? 'OK' : 'ERROR'}
                    </span>
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1">Case {f.caseId}</div>
                  {f.warnings.map((w, idx) => (
                    <p key={idx} className="text-[11px] text-amber-300 mt-1">{w}</p>
                  ))}
                  {f.error && <p className="text-[11px] text-red-400 mt-1">{f.error}</p>}
                </li>
              ))}
            </ul>
            <div className="min-w-0 rounded-xl border border-white/10 overflow-hidden">
              {selectedFile ? (
                <>
                  <div className="flex items-center gap-2 px-3 py-2 border-b border-white/10 bg-white/[3%]">
                    <span className="text-[11px] font-mono text-slate-300 truncate flex-1">{selectedFile.path}</span>
                    <button
                      type="button" className="btn-ghost text-[11px] py-1 px-2.5 flex items-center gap-1"
                      onClick={() => void copyCode(selectedFile)}
                    >
                      <Copy size={11} /> Copy
                    </button>
                  </div>
                  <SyntaxHighlighter
                    language={PRISM_LANG[selectedFile.language.toLowerCase()] ?? 'text'} style={oneDark}
                    customStyle={{ margin: 0, maxHeight: 480, fontSize: 12, background: 'rgba(0,0,0,0.3)' }}
                    showLineNumbers
                  >
                    {selectedFile.content}
                  </SyntaxHighlighter>
                </>
              ) : (
                <p className="p-4 text-xs text-slate-500">Select a file to preview.</p>
              )}
            </div>
          </div>
        )}
      </StepShell>

      {/* 5 PR */}
      <StepShell
        n={5} title="Raise pull request" enabled={files.length > 0} done={pr !== null} collapsible={false}
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="label" htmlFor="pr-branch">Branch name</label>
            <input id="pr-branch" className="input font-mono" value={prBranch} onChange={(e) => setPrBranch(e.target.value)} />
          </div>
          <div>
            <label className="label" htmlFor="pr-title">Title</label>
            <input id="pr-title" className="input" value={prTitle} onChange={(e) => setPrTitle(e.target.value)} />
          </div>
        </div>
        <div>
          <label className="label" htmlFor="pr-desc">Description</label>
          <textarea id="pr-desc" className="input min-h-[120px] text-xs" value={prDesc} onChange={(e) => setPrDesc(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input type="checkbox" checked={prDraft} onChange={(e) => setPrDraft(e.target.checked)} /> Open as draft
        </label>
        <button
          type="button" className="btn-primary text-xs py-2.5 px-4 flex items-center gap-1.5"
          onClick={() => setConfirmOpen(true)} disabled={!canPr || creatingPr || pr !== null}
        >
          <GitPullRequest size={13} /> Review &amp; create pull request
        </button>
        {pr && (
          <div className="p-4 rounded-xl border border-emerald-500/30 bg-emerald-500/10 flex items-center gap-3" role="status">
            <CheckCircle2 size={18} className="text-emerald-400 flex-shrink-0" />
            <div className="text-xs text-slate-200 flex-1">
              Pull request #{String(pr.id)} created{pr.draft ? ' (draft)' : ''} from <b className="font-mono">{pr.branch}</b> into{' '}
              <b className="font-mono">{pr.baseBranch}</b>.
            </div>
            <a
              href={pr.url} target="_blank" rel="noreferrer"
              className="text-xs font-bold text-emerald-300 hover:underline flex items-center gap-1"
            >
              Open PR <ExternalLink size={12} />
            </a>
          </div>
        )}
      </StepShell>

      {confirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div
            role="dialog" aria-modal="true" aria-labelledby="pr-confirm-title"
            className="card p-6 w-full max-w-md space-y-4"
          >
            <div className="flex items-center">
              <h2 id="pr-confirm-title" className="text-sm font-black tracking-wider text-white uppercase flex-1">
                Create pull request?
              </h2>
              <button
                type="button" aria-label="Close dialog" className="text-slate-400 hover:text-white"
                onClick={() => setConfirmOpen(false)} disabled={creatingPr}
              >
                <X size={16} />
              </button>
            </div>
            <dl className="text-xs space-y-2">
              {([
                ['Repository connection', repo?.name ?? ''], ['Base branch', branch.trim() || 'main'],
                ['New branch', prBranch], ['Files', String(chosen.length)], ['Draft', prDraft ? 'Yes' : 'No'],
              ] as [string, string][]).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4">
                  <dt className="text-slate-500">{k}</dt>
                  <dd className="text-white font-mono break-all text-right">{v}</dd>
                </div>
              ))}
            </dl>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn-ghost text-xs py-2 px-4" onClick={() => setConfirmOpen(false)} disabled={creatingPr}>
                Cancel
              </button>
              <button
                type="button" className="btn-primary text-xs py-2 px-4 flex items-center gap-1.5"
                onClick={createPr} disabled={creatingPr}
              >
                {creatingPr && <Loader2 size={12} className="animate-spin" />} Create pull request
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
