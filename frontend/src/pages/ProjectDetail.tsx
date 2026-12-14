import { useParams, Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { projectsApi, suitesApi } from '../utils/api'
import { usePipelineSocket } from '../hooks/usePipelineSocket'
import { useProjectStore } from '../store/projectStore'
import {
  Code, Play, CheckCircle2, XCircle, Clock, TrendingUp, Brain,
  Search, Layers, Code2, FlaskConical, Database, Wrench, Download,
  ChevronRight, Globe, Shield, BarChart3, FileText, Zap, Image, ListChecks
} from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import clsx from 'clsx'

const AGENTS = [
  { key: 'explorer', label: 'Explorer', Icon: Search, color: '#00d2ff', desc: 'Crawls & maps UI' },
  { key: 'analyst', label: 'Analyst', Icon: Layers, color: '#3a86ff', desc: 'Detects flows' },
  { key: 'generator', label: 'Generator', Icon: Code2, color: '#8338ec', desc: 'Writes tests' },
  { key: 'executor', label: 'Executor', Icon: FlaskConical, color: '#ff9f1c', desc: 'Runs suite' },
  { key: 'orchestrator', label: 'Orchestrator', Icon: Brain, color: '#bd00ff', desc: 'Coordinates' },
  { key: 'memorist', label: 'Memorist', Icon: Database, color: '#64748b', desc: 'Recalls patterns' },
]

const PAGE_TYPE_META: Record<string, { label: string; color: string; icon: any }> = {
  login: { label: 'Login Page', color: '#ff006e', icon: Shield },
  signup: { label: 'Sign Up Page', color: '#8338ec', icon: Code2 },
  contact: { label: 'Contact Form', color: '#3a86ff', icon: FileText },
  checkout: { label: 'Checkout/Pay', color: '#ff9f1c', icon: Zap },
  search: { label: 'Search Page', color: '#00d2ff', icon: Search },
  profile: { label: 'Profile Page', color: '#2ed573', icon: Brain },
  dashboard: { label: 'Dashboard', color: '#a29bfe', icon: BarChart3 },
  general: { label: 'General Page', color: '#64748b', icon: Globe },
}

export default function ProjectDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  usePipelineSocket(id || null)
  const { pipelineLogs, isRunning, activeAgent, agentStatuses, scenarioCount } = useProjectStore()

  const { data: project } = useQuery({
    queryKey: ['project', id],
    queryFn: () => projectsApi.get(id!).then(r => r.data.project),
    retry: false, refetchInterval: isRunning ? 3000 : false,
  })

  const { data: suites = [] } = useQuery({
    queryKey: ['suites', id],
    queryFn: () => suitesApi.list(id!).then(r => r.data.suites),
    retry: false, refetchInterval: isRunning ? 3000 : false,
  })

  const totalTests = suites.reduce((s: number, suite: any) => s + parseInt(suite.total_tests || 0), 0)
  const totalPassed = suites.reduce((s: number, suite: any) => s + parseInt(suite.passed || 0), 0)
  const totalFailed = suites.reduce((s: number, suite: any) => s + parseInt(suite.failed || 0), 0)
  const passRate = totalTests > 0 ? Math.round((totalPassed / totalTests) * 100) : 0

  const pageTypeMeta = project?.page_type ? PAGE_TYPE_META[project.page_type] || PAGE_TYPE_META.general : null

  async function downloadZip(suiteId: string, suiteName: string) {
    try {
      const res = await suitesApi.download(suiteId)
      const url = URL.createObjectURL(new Blob([res.data]))
      const a = document.createElement('a'); a.href = url
      a.download = `nextest-${suiteName.replace(/\s+/g, '-')}-${suiteId.slice(0, 8)}.zip`
      a.click(); URL.revokeObjectURL(url)
    } catch { alert('Download failed') }
  }

  const STATS = [
    { label: 'Pages Discovered', value: project?.pages_discovered || 0, color: '#3a86ff', icon: Globe },
    { label: 'Tests Passed', value: totalPassed, color: '#00d2ff', icon: CheckCircle2 },
    { label: 'Tests Failed', value: totalFailed, color: '#ff006e', icon: XCircle },
    { label: 'Pass Rate', value: `${passRate}%`, color: passRate >= 80 ? '#2ed573' : passRate >= 60 ? '#ffd32a' : '#ff4757', icon: TrendingUp },
  ]

  return (
    <div className="space-y-6 animate-fade-up">

      {/* â”€â”€ Header â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex items-start justify-between">
        <div className="flex-1 min-w-0 mr-4">
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #3a86ff, #8338ec)' }} />
            <h1 className="font-display text-2xl tracking-[0.1em] text-white truncate">{project?.name || 'Loading...'}</h1>
            {pageTypeMeta && (
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[9px] font-black tracking-wider uppercase flex-shrink-0"
                style={{ background: pageTypeMeta.color + '15', border: `1px solid ${pageTypeMeta.color}30`, color: pageTypeMeta.color }}>
                <pageTypeMeta.icon size={9} /> {pageTypeMeta.label}
              </div>
            )}
          </div>
          <p className="font-mono text-[11px] text-slate-500 ml-4 truncate">{project?.target_url}</p>
        </div>
        <div className="flex gap-2 flex-shrink-0">
          <Link to={`/projects/${id}/codebase`} className="btn-ghost flex items-center gap-1.5 text-xs py-2">
            <Code size={13} /> Codebase
          </Link>
          <Link to="/projects/new" className="btn-primary flex items-center gap-1.5 text-xs py-2 px-4">
            <Play size={13} /> New Run
          </Link>
        </div>
      </div>

      {/* â”€â”€ Stats â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="grid grid-cols-4 gap-4">
        {STATS.map(s => (
          <div key={s.label} className="stat-card p-5" style={{ background: s.color + '08', border: `1px solid ${s.color}20` }}>
            <div className="absolute -top-4 -right-4 w-16 h-16 rounded-full blur-2xl opacity-30 pointer-events-none"
              style={{ background: s.color }} />
            <div className="flex items-center justify-between relative z-10">
              <span className="label text-[9px] text-slate-500 !mb-0">{s.label}</span>
              <s.icon size={13} style={{ color: s.color }} />
            </div>
            <div className="font-display text-3xl font-black tracking-wider relative z-10"
              style={{ color: s.color, textShadow: `0 0 15px ${s.color}50` }}>{s.value}</div>
            {/* Pass rate bar for pass rate card */}
            {s.label === 'Pass Rate' && totalTests > 0 && (
              <div className="progress-bar relative z-10 mt-1">
                <div className="progress-fill" style={{ width: `${passRate}%`, background: s.color }} />
              </div>
            )}
          </div>
        ))}
      </div>

      {/* â”€â”€ Agent Pipeline Panel â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {(isRunning || Object.keys(agentStatuses).length > 0) && (
        <div className="card p-5 border-brand-400/20">
          <div className="section-header mb-4">
            <Brain size={11} className="text-brand-400" />
            AI Agent Pipeline
          </div>
          <div className="grid grid-cols-6 gap-3 mb-3">
            {AGENTS.map(({ key, label, Icon, color, desc }) => {
              const isActive = activeAgent === key
              const isDone = agentStatuses[key] === 'done'
              return (
                <div key={key} className={clsx(
                  'flex flex-col items-center gap-2 p-3 rounded-xl border text-center transition-all duration-300',
                  !isActive && !isDone && 'opacity-25'
                )} style={{
                  borderColor: isActive ? color : isDone ? color + '40' : 'rgba(255,255,255,0.06)',
                  background: isActive ? color + '12' : isDone ? color + '06' : 'rgba(255,255,255,0.02)',
                  boxShadow: isActive ? `0 0 15px ${color}25` : 'none',
                }}>
                  <div className={clsx('w-9 h-9 rounded-xl flex items-center justify-center border',
                    isActive && 'animate-pulse'
                  )} style={{
                    borderColor: isActive ? color : isDone ? color + '30' : 'rgba(255,255,255,0.08)',
                    background: isActive ? color + '20' : 'transparent',
                    boxShadow: isActive ? `0 0 12px ${color}40` : 'none',
                  }}>
                    <Icon size={15} color={isActive || isDone ? color : '#374151'} />
                  </div>
                  <span className="text-[9px] font-black tracking-wider uppercase"
                    style={{ color: isActive || isDone ? color : '#374151' }}>{label}</span>
                  <span className="text-[8px] text-slate-600 leading-tight">{desc}</span>
                  {isDone && <span className="text-[8px] text-emerald-400 font-bold">✓ done</span>}
                  {isActive && <div className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ backgroundColor: color }} />}
                </div>
              )
            })}
          </div>
          {scenarioCount > 0 && (
            <div className="flex items-center gap-2 text-[10px] px-3 py-2 rounded-xl border border-amber-500/20 bg-amber-500/8">
              <Database size={11} className="text-amber-400" />
              <span className="text-amber-400 font-bold">{scenarioCount} scenarios generated · AI memories stored for future runs</span>
            </div>
          )}
        </div>
      )}

      {/* â”€â”€ Self-Healing Selectors â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {suites.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div className="card px-5 py-3.5 flex items-center justify-between border-white/[8%]">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0" style={{ background: 'rgba(0,210,255,0.1)', border: '1px solid rgba(0,210,255,0.2)' }}>
                <Wrench size={12} className="text-brand-200" />
              </div>
              <div className="min-w-0">
                <span className="text-xs font-bold text-slate-200 block truncate">Self-Healing</span>
                <span className="text-[10px] text-slate-500">Repair selectors</span>
              </div>
            </div>
            <Link to={`/projects/${id}/heal`} className="btn-ghost text-[11px] py-1.5 px-3 flex-shrink-0">View <ChevronRight size={12} className="inline" /></Link>
          </div>
          <div className="card px-5 py-3.5 flex items-center justify-between border-white/[8%]">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0" style={{ background: 'rgba(255,0,110,0.1)', border: '1px solid rgba(255,0,110,0.2)' }}>
                <Image size={12} className="text-brand-400" />
              </div>
              <div className="min-w-0">
                <span className="text-xs font-bold text-slate-200 block truncate">Visual Regression</span>
                <span className="text-[10px] text-slate-500">Screenshot diff</span>
              </div>
            </div>
            <Link to={`/projects/${id}/visual`} className="btn-ghost text-[11px] py-1.5 px-3 flex-shrink-0">View <ChevronRight size={12} className="inline" /></Link>
          </div>
          <div className="card px-5 py-3.5 flex items-center justify-between border-white/[8%]">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0" style={{ background: 'rgba(58,134,255,0.1)', border: '1px solid rgba(58,134,255,0.2)' }}>
                <ListChecks size={12} className="text-brand-200" />
              </div>
              <div className="min-w-0">
                <span className="text-xs font-bold text-slate-200 block truncate">Requirements</span>
                <span className="text-[10px] text-slate-500">Analyze & scenarios</span>
              </div>
            </div>
            <Link to={`/projects/${id}/requirements`} className="btn-ghost text-[11px] py-1.5 px-3 flex-shrink-0">View <ChevronRight size={12} className="inline" /></Link>
          </div>
        </div>
      )}

      {/* â”€â”€ Live Logs â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {(isRunning || pipelineLogs.length > 0) && (
        <div className="rounded-2xl border border-white/10 overflow-hidden" style={{ background: 'rgba(1,1,8,0.95)' }}>
          <div className="px-5 py-3 border-b border-white/[8%] flex items-center gap-3">
            <div className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: '#00d2ff', boxShadow: isRunning ? '0 0 8px #00d2ff' : 'none', animation: isRunning ? 'pulse 2s infinite' : 'none' }} />
            <span className="font-display text-[11px] tracking-[0.2em] text-white uppercase">Live Output</span>
            {isRunning && <div className="ml-auto w-1.5 h-1.5 rounded-full bg-brand-200 animate-pulse" />}
          </div>
          <div className="h-48 font-mono text-[11px] overflow-y-auto p-4 terminal-scrollbar">
            {pipelineLogs.slice(-60).map((log: any, i: number) => (
              <div key={i} className={clsx(
                'mb-0.5',
                log.level === 'error' ? 'text-red-400' : log.level === 'success' ? 'text-emerald-400' : log.level === 'warn' ? 'text-amber-400' : 'text-slate-500'
              )}>
                <span className="text-slate-700 mr-1.5 text-[10px]">[{log.timestamp?.slice(11, 19)}]</span>
                {log.message}
              </div>
            ))}
            {isRunning && <span className="terminal-cursor inline-block text-brand-200 font-bold">█</span>}
          </div>
        </div>
      )}

      {/* â”€â”€ Test Suites Table (Feature 20: Download ZIP) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="card overflow-hidden border-white/[8%]">
        <div className="px-6 py-4 border-b border-white/5 flex items-center justify-between"
          style={{ background: 'rgba(255,255,255,0.02)' }}>
          <div className="flex items-center gap-2">
            <BarChart3 size={13} className="text-brand-200" />
            <span className="text-[11px] font-black tracking-[0.2em] text-white uppercase">Test Suites</span>
          </div>
          <Clock size={13} className="text-slate-500" />
        </div>

        {suites.length === 0 ? (
          <div className="py-20 text-center relative overflow-hidden">
            <div className="absolute inset-0 pointer-events-none"
              style={{ background: 'radial-gradient(ellipse at 50% 50%, rgba(131,56,236,0.06) 0%, transparent 60%)' }} />
            <TrendingUp size={36} className="mx-auto mb-4 text-brand-400/20 animate-float" />
            <p className="text-slate-400 font-mono text-sm mb-1.5 tracking-wider">No suites generated yet</p>
            <p className="text-slate-600 text-xs">Run the pipeline to generate your first test suite</p>
          </div>
        ) : (
          <table className="w-full">
            <thead>
              <tr className="border-b border-white/5" style={{ background: 'rgba(255,255,255,0.015)' }}>
                {['Suite Name', 'Framework', 'Tests', 'Passed', 'Failed', 'Pass Rate', 'Status', 'Actions'].map(h => (
                  <th key={h} className="px-5 py-3.5 text-left text-[9px] tracking-[0.2em] text-slate-500 font-black uppercase">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {suites.map((suite: any) => {
                const total = parseInt(suite.total_tests) || 0
                const passed = parseInt(suite.passed) || 0
                const failed = parseInt(suite.failed) || 0
                const pct = total > 0 ? Math.round(passed / total * 100) : 0
                return (
                  <tr key={suite.id} className="border-b border-white/[4%] hover:bg-white/[3%] transition-all group cursor-pointer"
                    onClick={() => navigate(`/projects/${id}/suites/${suite.id}`)}>
                    <td className="px-5 py-4 font-bold text-slate-200 text-sm group-hover:text-white transition-colors">
                      {suite.name}
                    </td>
                    <td className="px-5 py-4">
                      <span className="tag capitalize text-[9px]">{suite.framework}</span>
                    </td>
                    <td className="px-5 py-4 font-mono text-xs text-slate-400">{total}</td>
                    <td className="px-5 py-4 font-mono text-xs font-bold" style={{ color: '#00d2ff' }}>{passed}</td>
                    <td className="px-5 py-4 font-mono text-xs font-bold" style={{ color: total > 0 && failed > 0 ? '#ff006e' : '#374151' }}>{failed}</td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-black"
                          style={{ color: pct >= 80 ? '#2ed573' : pct >= 60 ? '#ffd32a' : '#ff4757' }}>{pct}%</span>
                        <div className="w-14 progress-bar">
                          <div className="progress-fill" style={{ width: `${pct}%`, background: pct >= 80 ? '#2ed573' : pct >= 60 ? '#ffd32a' : '#ff4757' }} />
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-1.5">
                        <div className={clsx('w-1.5 h-1.5 rounded-full',
                          suite.status === 'completed' ? 'bg-emerald-400' : suite.status === 'failed' ? 'bg-red-400' : suite.status === 'running' ? 'bg-brand-200 animate-pulse' : 'bg-slate-500'
                        )} />
                        <span className={clsx('text-[10px] font-black tracking-wider uppercase',
                          suite.status === 'completed' ? 'text-emerald-400' : suite.status === 'failed' ? 'text-red-400' : suite.status === 'running' ? 'text-brand-200' : 'text-slate-500'
                        )}>{suite.status}</span>
                      </div>
                    </td>
                    {/* Feature 20: Download ZIP button */}
                    <td className="px-5 py-4">
                      <button onClick={e => { e.stopPropagation(); downloadZip(suite.id, suite.name) }}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[10px] font-bold border border-white/10 text-slate-400 hover:border-brand-200/40 hover:text-brand-200 hover:bg-brand-200/8 transition-all">
                        <Download size={11} /> ZIP
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

