import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useProjectStore, type Project } from '../store/projectStore'
import { projectsApi } from '../utils/api'
import { useEffect } from 'react'
import {
  Plus, CheckCircle, XCircle, TrendingUp, Zap, Globe, Brain,
  Play, Download, Shield, Search, Code2, FlaskConical, BarChart3
} from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell, PieChart, Pie } from 'recharts'
import clsx from 'clsx'

const STATUS_META: Record<string, { color: string; glow: string; dot: string }> = {
  done: { color: 'text-emerald-400', glow: 'shadow-[0_0_8px_rgba(52,211,153,0.6)]', dot: 'bg-emerald-400' },
  error: { color: 'text-red-400', glow: 'shadow-[0_0_8px_rgba(248,113,113,0.6)]', dot: 'bg-red-400' },
  analyzing: { color: 'text-brand-200', glow: 'shadow-[0_0_8px_rgba(0,210,255,0.6)]', dot: 'bg-brand-200' },
  generating: { color: 'text-brand-400', glow: 'shadow-[0_0_8px_rgba(131,56,236,0.6)]', dot: 'bg-brand-400' },
  executing: { color: 'text-amber-400', glow: 'shadow-[0_0_8px_rgba(251,191,36,0.6)]', dot: 'bg-amber-400' },
  idle: { color: 'text-slate-500', glow: '', dot: 'bg-slate-500' },
}

const FEATURE_CARDS = [
  { icon: Globe, label: 'Auto Crawl', desc: 'Any website', color: '#00d2ff', num: '01' },
  { icon: Search, label: 'UI Extraction', desc: 'JSON UI map', color: '#3a86ff', num: '02' },
  { icon: Brain, label: 'AI Generate', desc: '12-20 tests', color: '#8338ec', num: '03' },
  { icon: Code2, label: '5 Frameworks', desc: 'PY/Java/TS', color: '#ff006e', num: '04' },
  { icon: Play, label: 'Auto Execute', desc: '1-click run', color: '#ff9f1c', num: '05' },
  { icon: Download, label: 'Download ZIP', desc: 'Full project', color: '#2ed573', num: '06' },
  { icon: BarChart3, label: 'HTML Report', desc: 'Downloadable', color: '#a29bfe', num: '07' },
  { icon: Shield, label: 'Risk Testing', desc: 'AI-prioritized', color: '#fd79a8', num: '08' },
]

/** Normalize API project (snake_case) so UI has camelCase fields */
function normalizeProject(p: Record<string, unknown>): Project {
  return {
    ...(p as unknown as Project),
    targetUrl: (p.target_url as string) ?? (p.targetUrl as string),
    updatedAt: (p.updated_at as string) ?? (p.updatedAt as string),
    createdAt: (p.created_at as string) ?? (p.createdAt as string),
  }
}

export default function Dashboard() {
  const navigate = useNavigate()
  const { projects, setProjects } = useProjectStore()

  const { data, isLoading, isError } = useQuery({
    queryKey: ['projects'],
    queryFn: () => projectsApi.list().then((r) => r.data),
    retry: false,
  })

  useEffect(() => {
    if (data?.projects && Array.isArray(data.projects)) {
      setProjects((data.projects as Record<string, unknown>[]).map(normalizeProject))
    }
  }, [data, setProjects])

  const displayProjects =
    Array.isArray(projects) && projects.length > 0 ? projects : DEMO_PROJECTS

  if (isLoading) {
    return (
      <div className="space-y-8 animate-fade-up">
        <div className="flex items-center justify-between">
          <div className="h-8 w-48 bg-white/10 rounded animate-pulse" />
          <div className="h-10 w-36 bg-white/10 rounded animate-pulse" />
        </div>
        <div className="grid grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="stat-card h-24 animate-pulse bg-white/5" />
          ))}
        </div>
        <div className="card p-8 flex flex-col items-center justify-center py-24 gap-4">
          <div className="w-12 h-12 rounded-xl bg-brand-400/20 animate-pulse" />
          <p className="text-slate-400 text-sm font-mono tracking-wider">Loading projects…</p>
        </div>
      </div>
    )
  }

  const totalTests = displayProjects.reduce((s, p) => s + (p.suites?.[0]?.tests?.length || 0), 0)
  const totalPassed = displayProjects.reduce((s, p) => s + (p.suites?.[0]?.tests?.filter((t: any) => t.status === 'pass')?.length || 0), 0)
  const totalFailed = displayProjects.reduce((s, p) => s + (p.suites?.[0]?.tests?.filter((t: any) => t.status === 'fail')?.length || 0), 0)
  const passRate = totalTests > 0 ? Math.round((totalPassed / totalTests) * 100) : 0

  const chartData = displayProjects.slice(0, 6).map(p => ({
    name: p.name.slice(0, 10),
    pass: p.suites?.[0]?.tests?.filter((t: any) => t.status === 'pass')?.length || 0,
    fail: p.suites?.[0]?.tests?.filter((t: any) => t.status === 'fail')?.length || 0,
  }))

  const pieData = [
    { name: 'Passed', value: totalPassed || 1, fill: '#00d2ff' },
    { name: 'Failed', value: totalFailed || 0, fill: '#ff006e' },
  ]

  const STATS = [
    { label: 'Projects', value: displayProjects.length, icon: Globe, color: '#3a86ff', bg: 'rgba(58,134,255,0.08)', border: 'rgba(58,134,255,0.2)' },
    { label: 'Tests Passed', value: totalPassed, icon: CheckCircle, color: '#00d2ff', bg: 'rgba(0,210,255,0.08)', border: 'rgba(0,210,255,0.2)' },
    { label: 'Tests Failed', value: totalFailed, icon: XCircle, color: '#ff006e', bg: 'rgba(255,0,110,0.08)', border: 'rgba(255,0,110,0.2)' },
    { label: 'Pass Rate', value: `${passRate}%`, icon: TrendingUp, color: passRate >= 80 ? '#2ed573' : passRate >= 60 ? '#ffd32a' : '#ff4757', bg: 'rgba(46,213,115,0.08)', border: 'rgba(46,213,115,0.2)' },
  ]

  return (
    <div className="space-y-8 animate-fade-up">

      {/* â”€â”€ Header â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #00d2ff, #8338ec)' }} />
            <h1 className="font-display text-3xl tracking-[0.12em] text-white">COMMAND CENTER</h1>
          </div>
          <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">Autonomous Testing Matrix · All 20+ Features Active</p>
        </div>
        <button onClick={() => navigate('/projects/new')} className="btn-primary flex items-center gap-2 px-5">
          <Plus size={15} />
          <span className="font-black tracking-widest text-xs">NEW PROJECT</span>
        </button>
      </div>

      {/* â”€â”€ Feature Capabilities Strip â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="rounded-2xl border border-white/[8%] overflow-hidden"
        style={{ background: 'linear-gradient(135deg, rgba(10,10,20,0.9) 0%, rgba(6,6,15,0.95) 100%)' }}>
        <div className="px-6 py-3 border-b border-white/5 flex items-center gap-2">
          <Zap size={12} className="text-amber-400" />
          <span className="text-[10px] font-black tracking-[0.2em] text-amber-400/80 uppercase">AI Capabilities</span>
          <span className="ml-auto text-[9px] font-bold text-emerald-400/70 tracking-wider">20+ FEATURES ACTIVE</span>
        </div>
        <div className="grid grid-cols-8 divide-x divide-white/5">
          {FEATURE_CARDS.map(f => (
            <div key={f.label} className="p-4 text-center group hover:bg-white/[3%] transition-colors cursor-default">
              <div className="w-8 h-8 rounded-xl mx-auto mb-2.5 flex items-center justify-center"
                style={{ background: f.color + '15', border: `1px solid ${f.color}30` }}>
                <f.icon size={14} style={{ color: f.color }} />
              </div>
              <div className="text-[9px] font-black tracking-wider text-white uppercase leading-tight mb-0.5">{f.label}</div>
              <div className="text-[8px] text-slate-500 font-mono">{f.desc}</div>
            </div>
          ))}
        </div>
      </div>

      {/* â”€â”€ Stats â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="grid grid-cols-4 gap-4">
        {STATS.map((s) => (
          <div key={s.label} className="stat-card" style={{ background: s.bg, border: `1px solid ${s.border}` }}>
            <div className="absolute inset-0 rounded-2xl pointer-events-none overflow-hidden">
              <div className="absolute -top-6 -right-6 w-20 h-20 rounded-full blur-2xl opacity-40"
                style={{ background: s.color }} />
            </div>
            <div className="flex items-center justify-between relative z-10">
              <span className="label text-[9px] text-slate-500 !mb-0 !tracking-[0.2em]">{s.label}</span>
              <div className="w-7 h-7 rounded-lg flex items-center justify-center"
                style={{ background: s.color + '20', border: `1px solid ${s.color}30` }}>
                <s.icon size={13} style={{ color: s.color }} />
              </div>
            </div>
            <div className="font-display text-4xl font-black tracking-widest relative z-10 animate-count"
              style={{ color: s.color, textShadow: `0 0 20px ${s.color}60` }}>
              {s.value}
            </div>
          </div>
        ))}
      </div>

      {/* â”€â”€ Charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="grid grid-cols-3 gap-5">

        {/* Bar Chart */}
        <div className="card p-6 col-span-2 relative overflow-hidden">
          <div className="absolute inset-0 pointer-events-none"
            style={{ background: 'radial-gradient(ellipse at 80% 0%, rgba(0,210,255,0.06) 0%, transparent 60%)' }} />
          <div className="section-header relative z-10">
            <BarChart3 size={12} className="text-brand-200" />
            Performance Telemetry
          </div>
          {chartData.length > 0 ? (
            <div className="relative z-10">
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={chartData} barSize={18} barGap={4}>
                  <XAxis dataKey="name" tick={{ fill: '#374151', fontSize: 10, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} dy={8} />
                  <YAxis tick={{ fill: '#374151', fontSize: 10, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} dx={-8} />
                  <Tooltip
                    contentStyle={{ background: 'rgba(5,5,15,0.95)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 12, fontSize: 11, backdropFilter: 'blur(20px)' }}
                    labelStyle={{ color: '#fff', fontWeight: 700, letterSpacing: '0.1em' }}
                    cursor={{ fill: 'rgba(255,255,255,0.03)', radius: 4 }}
                  />
                  <Bar dataKey="pass" name="Passed" radius={[4, 4, 0, 0]}>
                    {chartData.map((_, i) => <Cell key={i} fill="#00d2ff" fillOpacity={0.85} />)}
                  </Bar>
                  <Bar dataKey="fail" name="Failed" radius={[4, 4, 0, 0]}>
                    {chartData.map((_, i) => <Cell key={i} fill="#ff006e" fillOpacity={0.85} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-48 flex flex-col items-center justify-center text-slate-500 gap-3 border border-dashed border-white/[8%] rounded-xl relative z-10">
              <BarChart3 size={28} className="text-brand-200/20 animate-float" />
              <span className="text-[11px] font-mono tracking-[0.2em] text-brand-400/50 animate-pulse uppercase">Awaiting telemetry data</span>
            </div>
          )}
        </div>

        {/* Pass Rate Donut + Engine Status */}
        <div className="card p-6 flex flex-col gap-4 relative overflow-hidden">
          <div className="section-header">
            <TrendingUp size={12} className="text-brand-400" />
            Health
          </div>

          {/* Donut */}
          <div className="flex items-center justify-center">
            <div className="relative">
              <PieChart width={120} height={120}>
                <Pie data={pieData} cx={55} cy={55} innerRadius={38} outerRadius={52}
                  dataKey="value" strokeWidth={0} startAngle={90} endAngle={-270}>
                  {pieData.map((entry, i) => <Cell key={i} fill={entry.fill} opacity={0.9} />)}
                </Pie>
              </PieChart>
              <div className="absolute inset-0 flex items-center justify-center flex-col">
                <div className="font-display text-xl font-black" style={{ color: passRate >= 80 ? '#00d2ff' : passRate >= 60 ? '#ffd32a' : '#ff006e' }}>
                  {passRate}%
                </div>
                <div className="text-[8px] text-slate-500 font-black tracking-wider uppercase">Pass Rate</div>
              </div>
            </div>
          </div>

          <div className="space-y-2">
            {[
              { label: 'Total Tests', value: totalTests, color: '#3a86ff' },
              { label: 'Projects', value: displayProjects.length, color: '#8338ec' },
            ].map(item => (
              <div key={item.label} className="flex items-center justify-between p-2.5 rounded-xl border border-white/5 bg-white/[3%]">
                <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">{item.label}</span>
                <span className="font-mono text-sm font-black" style={{ color: item.color }}>{item.value}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* â”€â”€ Projects Table â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="card overflow-hidden border-white/[8%]">
        <div className="px-6 py-4 border-b border-white/5 flex items-center justify-between"
          style={{ background: 'rgba(255,255,255,0.02)' }}>
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
            <span className="text-[11px] font-black tracking-[0.2em] text-white uppercase">Active Projects</span>
          </div>
          <span className="text-[9px] font-mono text-slate-500 tracking-wider">{displayProjects.length} entries</span>
        </div>

        {displayProjects.length === 0 ? (
          <div className="py-24 text-center relative overflow-hidden">
            <div className="absolute inset-0 pointer-events-none"
              style={{ background: 'radial-gradient(ellipse at 50% 50%, rgba(131,56,236,0.08) 0%, transparent 60%)' }} />
            <Globe size={40} className="mx-auto mb-5 text-brand-400/20 animate-float" />
            <p className="text-slate-400 font-mono text-sm mb-2 tracking-wider">No projects yet</p>
            <p className="text-slate-600 text-xs mb-8">Initialize a project to begin autonomous testing</p>
            <button onClick={() => navigate('/projects/new')} className="btn-primary flex items-center gap-2 mx-auto">
              <Plus size={14} /> Start Testing
            </button>
          </div>
        ) : (
          <table className="w-full">
            <thead>
              <tr className="border-b border-white/5" style={{ background: 'rgba(255,255,255,0.015)' }}>
                {['Project', 'Target URL', 'Framework', 'Test Results', 'Status', 'Last Run'].map(h => (
                  <th key={h} className="px-5 py-3.5 text-left text-[9px] tracking-[0.2em] text-slate-500 font-black uppercase">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {displayProjects.map((p) => {
                const suite = p.suites?.[0]
                const tests = suite?.tests || []
                const pass = tests.filter((t: any) => t.status === 'pass').length
                const total = tests.length
                const pct = total > 0 ? Math.round(pass / total * 100) : 0
                const meta = STATUS_META[p.status] || STATUS_META.idle
                return (
                  <tr key={p.id}
                    className="border-b border-white/[4%] hover:bg-white/[3%] cursor-pointer transition-all group"
                    onClick={() => navigate(`/projects/${p.id}`)}>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-xl flex items-center justify-center text-sm font-black flex-shrink-0"
                          style={{ background: 'linear-gradient(135deg, rgba(131,56,236,0.3), rgba(0,210,255,0.2))', border: '1px solid rgba(131,56,236,0.3)' }}>
                          {p.name.charAt(0)}
                        </div>
                        <span className="text-sm font-semibold text-slate-200 group-hover:text-white transition-colors tracking-wide">{p.name}</span>
                      </div>
                    </td>
                    <td className="px-5 py-4 font-mono text-[11px] text-brand-400/80 max-w-[180px] truncate group-hover:text-brand-300 transition-colors">
                      {p.targetUrl}
                    </td>
                    <td className="px-5 py-4">
                      <span className="tag capitalize text-[10px]">{p.framework}</span>
                    </td>
                    <td className="px-5 py-4">
                      {total > 0 ? (
                        <div className="flex items-center gap-3">
                          <div className="flex items-center gap-1 font-mono text-xs">
                            <span className="text-emerald-400 font-black">{pass}</span>
                            <span className="text-slate-600">/</span>
                            <span className="text-slate-400">{total}</span>
                          </div>
                          <div className="w-16 h-1.5 rounded-full overflow-hidden bg-white/[8%]">
                            <div className="h-full rounded-full transition-all"
                              style={{ width: `${pct}%`, background: pct >= 80 ? '#00d2ff' : pct >= 60 ? '#ffd32a' : '#ff006e' }} />
                          </div>
                        </div>
                      ) : <span className="text-slate-600 font-mono text-xs">â€”</span>}
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2">
                        <div className={clsx('w-1.5 h-1.5 rounded-full', meta.dot,
                          ['analyzing', 'executing', 'generating'].includes(p.status) ? 'animate-pulse' : '')} />
                        <span className={clsx('text-[10px] font-black tracking-wider uppercase', meta.color)}>{p.status}</span>
                      </div>
                    </td>
                    <td className="px-5 py-4 text-[10px] font-mono text-slate-500 tracking-wider">
                      {formatDistanceToNow(new Date(p.updatedAt), { addSuffix: true })}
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

const DEMO_PROJECTS = [
  {
    id: 'demo-1', name: 'E-Commerce Suite', targetUrl: 'https://shop.example.com',
    framework: 'playwright' as const, status: 'done' as const,
    suites: [{
      id: 's1', name: 'Full Matrix', framework: 'playwright' as const, status: 'completed' as const, createdAt: new Date().toISOString(),
      tests: [...Array(24).fill({ status: 'pass', name: 't', id: 't1', duration: 1, steps: [], type: 'functional' as const }),
      ...Array(2).fill({ status: 'fail', name: 'f', id: 'f1', duration: 1, steps: [], type: 'negative' as const })]
    }],
    createdAt: new Date(Date.now() - 86400000).toISOString(),
    updatedAt: new Date(Date.now() - 3600000).toISOString(),
  },
  {
    id: 'demo-2', name: 'Auth Gateway', targetUrl: 'https://auth.example.com',
    framework: 'python-playwright' as const, status: 'done' as const,
    suites: [{
      id: 's2', name: 'Security Suite', framework: 'python-playwright' as const, status: 'completed' as const, createdAt: new Date().toISOString(),
      tests: [...Array(18).fill({ status: 'pass', name: 't', id: 't1', duration: 1, steps: [], type: 'functional' as const })]
    }],
    createdAt: new Date(Date.now() - 172800000).toISOString(),
    updatedAt: new Date(Date.now() - 7200000).toISOString(),
  },
]

