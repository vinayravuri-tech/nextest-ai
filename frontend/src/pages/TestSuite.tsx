import { useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { suitesApi } from '../utils/api'
import {
  Download, CheckCircle2, XCircle, Clock, FileCode2,
  Code2, AlertTriangle, ChevronDown, ChevronRight, TrendingUp
} from 'lucide-react'
import { useState } from 'react'
import clsx from 'clsx'
import toast from 'react-hot-toast'

const FRAMEWORK_META: Record<string, { icon: string; color: string; label: string }> = {
  'playwright': { icon: '🎭', color: '#00d2ff', label: 'Playwright TypeScript' },
  'python-playwright': { icon: '🐍', color: '#3a86ff', label: 'Playwright Python' },
  'python-selenium': { icon: '🔬', color: '#8338ec', label: 'Selenium Python' },
  'java-selenium': { icon: '☕', color: '#ff9f1c', label: 'Selenium Java (Maven POM)' },
  'java-playwright': { icon: '⚡', color: '#ff006e', label: 'Playwright Java (JUnit 5)' },
}

export default function TestSuite() {
  const { id: projectId, suiteId } = useParams<{ id: string; suiteId: string }>()
  const [activeScript, setActiveScript] = useState<string | null>(null)
  const [tab, setTab] = useState<'tests' | 'scripts'>('tests')
  const [expandedErrors, setExpandedErrors] = useState<Set<string>>(new Set())

  const { data, isLoading } = useQuery({
    queryKey: ['suite', suiteId],
    queryFn: () => suitesApi.get(suiteId!).then(r => r.data.suite),
    retry: false,
  })

  async function handleDownload() {
    try {
      const res = await suitesApi.download(suiteId!)
      const url = URL.createObjectURL(new Blob([res.data]))
      const a = document.createElement('a')
      a.href = url; a.download = `nextest-suite-${suiteId?.slice(0, 8)}.zip`; a.click()
      URL.revokeObjectURL(url)
      toast.success('Suite downloaded!', { style: { background: '#0a0a12', color: '#00d2ff', border: '1px solid rgba(0,210,255,0.3)', borderRadius: '12px' } })
    } catch { toast.error('Download failed') }
  }

  function toggleError(id: string) {
    setExpandedErrors(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const tests = data?.tests || []
  const scripts = data?.scripts || []
  const passed = tests.filter((t: any) => t.status === 'pass').length
  const failed = tests.filter((t: any) => t.status === 'fail').length
  const pct = tests.length ? Math.round((passed / tests.length) * 100) : 0
  const fwMeta = FRAMEWORK_META[data?.framework || 'playwright'] || FRAMEWORK_META['playwright']

  if (isLoading) return (
    <div className="flex items-center justify-center h-64">
      <div className="text-center">
        <div className="w-10 h-10 rounded-full border-2 border-brand-400 border-t-transparent animate-spin mx-auto mb-3" />
        <span className="text-sm text-slate-400 font-mono tracking-wider">Loading suite...</span>
      </div>
    </div>
  )

  return (
    <div className="space-y-6 animate-fade-up">

      {/* â”€â”€ Header â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: `linear-gradient(180deg, ${fwMeta.color}, ${fwMeta.color}80)` }} />
            <h1 className="font-display text-2xl tracking-[0.1em] text-white">TEST SUITE</h1>
          </div>
          <div className="flex items-center gap-2 ml-4">
            <span className="text-xl">{fwMeta.icon}</span>
            <span className="text-[11px] font-bold tracking-wider" style={{ color: fwMeta.color }}>{fwMeta.label}</span>
            <span className="text-slate-600 mx-1">Â·</span>
            <span className="text-[11px] text-slate-500 font-mono">{data?.name}</span>
          </div>
        </div>
        {/* Feature 20: Download ZIP */}
        <button onClick={handleDownload}
          className="btn-primary flex items-center gap-2 py-2.5 px-5">
          <Download size={14} /> Download ZIP Suite
        </button>
      </div>

      {/* â”€â”€ Stats â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="grid grid-cols-4 gap-4">
        {[
          { label: 'Total Tests', value: tests.length, color: '#3a86ff', icon: Code2 },
          { label: 'Passed', value: passed, color: '#00d2ff', icon: CheckCircle2 },
          { label: 'Failed', value: failed, color: '#ff006e', icon: XCircle },
          { label: 'Pass Rate', value: `${pct}%`, color: pct >= 80 ? '#2ed573' : pct >= 60 ? '#ffd32a' : '#ff4757', icon: TrendingUp },
        ].map(s => (
          <div key={s.label} className="stat-card p-5" style={{ background: s.color + '08', border: `1px solid ${s.color}20` }}>
            <div className="absolute -top-4 -right-4 w-14 h-14 rounded-full blur-xl opacity-25 pointer-events-none" style={{ background: s.color }} />
            <div className="flex items-center justify-between relative z-10">
              <span className="label text-[9px] text-slate-500 !mb-0">{s.label}</span>
              <s.icon size={13} style={{ color: s.color }} />
            </div>
            <div className="font-display text-3xl font-black tracking-wider relative z-10"
              style={{ color: s.color, textShadow: `0 0 15px ${s.color}50` }}>{s.value}</div>
          </div>
        ))}
      </div>

      {/* Pass rate bar */}
      <div className="card p-4">
        <div className="flex justify-between text-[10px] mb-2">
          <span className="text-slate-500 tracking-[0.15em] font-black uppercase">Pass Rate</span>
          <span className="font-black" style={{ color: pct >= 80 ? '#2ed573' : pct >= 60 ? '#ffd32a' : '#ff4757' }}>{pct}%</span>
        </div>
        <div className="progress-bar h-2">
          <div className="progress-fill"
            style={{ width: `${pct}%`, background: pct >= 80 ? 'linear-gradient(90deg, #2ed573, #00d2ff)' : pct >= 60 ? '#ffd32a' : 'linear-gradient(90deg, #ff4757, #ff006e)' }} />
        </div>
        <div className="flex justify-between text-[9px] font-mono text-slate-600 mt-1.5">
          <span>{passed} passed</span>
          <span>{failed} failed</span>
        </div>
      </div>

      {/* â”€â”€ Tabs â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="card overflow-hidden border-white/[8%]">
        <div className="flex border-b border-white/[8%]">
          {(['tests', 'scripts'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={clsx('px-6 py-3.5 text-[10px] font-black tracking-[0.15em] uppercase transition-all border-b-2',
                tab === t ? 'border-b-2 text-white' : 'border-transparent text-slate-500 hover:text-slate-300'
              )} style={tab === t ? { borderColor: fwMeta.color, color: fwMeta.color } : {}}>
              {t === 'tests' ? `📋 Test Results (${tests.length})` : `📁 Generated Scripts (${scripts.length})`}
            </button>
          ))}
        </div>

        <div className="p-5">
          {/* â”€â”€ Tests Tab â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
          {tab === 'tests' && (
            <div className="overflow-x-auto">
              {tests.length === 0 ? (
                <div className="text-center py-16">
                  <TrendingUp size={32} className="mx-auto mb-4 text-brand-400/20 animate-float" />
                  <p className="text-slate-500 text-sm">No test results yet</p>
                </div>
              ) : (
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-white/[8%]">
                      {['Status', 'Test Name', 'Type', 'Duration', 'Error'].map(h => (
                        <th key={h} className="px-4 py-3 text-left text-[9px] tracking-[0.15em] text-slate-500 font-black uppercase">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {tests.map((t: any, idx: number) => (
                      <>
                        <tr key={t.id || idx} className={clsx(
                          'border-b border-white/5 hover:bg-white/[3%] transition-colors group',
                          t.status === 'fail' && 'bg-red-500/3'
                        )}>
                          <td className="px-4 py-3.5">
                            {t.status === 'pass'
                              ? <div className="flex items-center gap-1.5"><CheckCircle2 size={13} className="text-emerald-400" /><span className="text-[10px] font-black text-emerald-400 tracking-wider">PASS</span></div>
                              : <div className="flex items-center gap-1.5"><XCircle size={13} className="text-red-400" /><span className="text-[10px] font-black text-red-400 tracking-wider">FAIL</span></div>
                            }
                          </td>
                          <td className="px-4 py-3.5 text-slate-200 text-sm font-medium">{t.name}</td>
                          <td className="px-4 py-3.5">
                            <span className="tag text-[9px] capitalize">{t.type || 'functional'}</span>
                          </td>
                          <td className="px-4 py-3.5 font-mono text-[10px] text-slate-500">
                            {t.duration_ms ? `${t.duration_ms}ms` : 'â€”'}
                          </td>
                          <td className="px-4 py-3.5">
                            {t.error_msg && (
                              <button onClick={() => toggleError(t.id || String(idx))}
                                className="flex items-center gap-1.5 text-[10px] text-red-400/70 hover:text-red-400 transition-colors font-bold">
                                <AlertTriangle size={11} />
                                {expandedErrors.has(t.id || String(idx)) ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
                                View Error
                              </button>
                            )}
                          </td>
                        </tr>
                        {/* Feature 17: Error logs & stack trace */}
                        {t.error_msg && expandedErrors.has(t.id || String(idx)) && (
                          <tr key={`${t.id || idx}-err`} className="border-b border-white/5">
                            <td colSpan={5} className="px-4 pb-3 pt-1">
                              <div className="rounded-xl border border-red-500/20 bg-red-500/5 p-3">
                                <div className="flex items-center gap-2 mb-2">
                                  <AlertTriangle size={11} className="text-red-400" />
                                  <span className="text-[10px] font-black text-red-400 tracking-wider uppercase">Error / Stack Trace</span>
                                </div>
                                <pre className="font-mono text-[10px] text-red-300/80 whitespace-pre-wrap overflow-x-auto leading-relaxed">{t.error_msg}</pre>
                                {/* Feature 16: Screenshot if available */}
                                {t.screenshot && (
                                  <div className="mt-3 text-[10px] text-slate-500 font-mono">
                                    📸 Screenshot:{' '}
                                    <a
                                      href={t.screenshot}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="text-brand-200 hover:text-brand-100 underline underline-offset-4"
                                    >
                                      open
                                    </a>
                                  </div>
                                )}
                              </div>
                            </td>
                          </tr>
                        )}
                      </>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {/* â”€â”€ Scripts Tab (Features 9â€“12) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
          {tab === 'scripts' && (
            <div className="space-y-2">
              {scripts.length === 0 ? (
                <div className="text-center py-16">
                  <FileCode2 size={32} className="mx-auto mb-4 text-brand-400/20 animate-float" />
                  <p className="text-slate-500 text-sm">No scripts generated yet</p>
                </div>
              ) : (
                <>
                  <div className="flex items-center gap-2 mb-4 p-3 rounded-xl border border-white/[8%] bg-white/[2%]">
                    <span className="text-xl">{fwMeta.icon}</span>
                    <div>
                      <div className="text-xs font-bold text-white">{fwMeta.label} â€” Generated Test Suite</div>
                      <div className="text-[10px] text-slate-500">{scripts.length} files Â· Click any file to view code</div>
                    </div>
                    <button onClick={handleDownload} className="ml-auto btn-ghost flex items-center gap-1.5 py-1.5 px-3 text-[10px]">
                      <Download size={11} /> Download ZIP
                    </button>
                  </div>
                  {scripts.map((s: any) => (
                    <div key={s.file_path}
                      className={clsx('rounded-xl border transition-all cursor-pointer overflow-hidden',
                        activeScript === s.file_path ? 'border-brand-200/30 bg-black/40' : 'border-white/[8%] bg-white/[2%] hover:border-white/15'
                      )}
                      onClick={() => setActiveScript(activeScript === s.file_path ? null : s.file_path)}>
                      <div className="flex items-center gap-3 px-4 py-3">
                        <FileCode2 size={12} className="text-brand-200 flex-shrink-0" />
                        <span className="font-mono text-[11px] text-slate-300 flex-1">{s.file_path}</span>
                        <div className="flex items-center gap-2">
                          {s.content && (
                            <span className="text-[9px] text-slate-600 font-mono">{s.content.split('\n').length} lines</span>
                          )}
                          {activeScript === s.file_path
                            ? <ChevronDown size={13} className="text-slate-500" />
                            : <ChevronRight size={13} className="text-slate-500" />
                          }
                        </div>
                      </div>
                      {activeScript === s.file_path && s.content && (
                        <div className="border-t border-white/[8%] overflow-hidden">
                          <div className="flex items-center justify-between px-4 py-2 border-b border-white/5" style={{ background: 'rgba(0,0,0,0.3)' }}>
                            <span className="text-[9px] font-mono text-slate-600">{s.file_path}</span>
                            <Clock size={10} className="text-slate-700" />
                          </div>
                          <div className="max-h-72 overflow-y-auto terminal-scrollbar p-4 bg-[#010108]">
                            <pre className="font-mono text-[11px] text-slate-300 leading-relaxed whitespace-pre-wrap">{s.content}</pre>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

