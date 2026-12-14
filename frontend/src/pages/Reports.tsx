import { useQuery } from '@tanstack/react-query'
import { reportsApi } from '../utils/api'
import { Download, FileText, TrendingUp, BarChart3, CheckCircle2, XCircle, Zap } from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import clsx from 'clsx'
import toast from 'react-hot-toast'

export default function Reports() {
  const { data: reports = [], isLoading } = useQuery({
    queryKey: ['reports'],
    queryFn: () => reportsApi.list().then(r => r.data.reports),
    retry: false,
  })

  async function downloadHtml(id: string, name: string) {
    try {
      const res = await reportsApi.downloadHtml(id)
      const url = URL.createObjectURL(new Blob([res.data], { type: 'text/html' }))
      const a = document.createElement('a'); a.href = url
      a.download = `nextest-report-${name?.replace(/\s+/g, '-') || id}.html`; a.click()
      URL.revokeObjectURL(url)
      toast.success('HTML report downloaded', { style: { background: '#0a0a12', color: '#00d2ff', border: '1px solid rgba(0,210,255,0.3)', borderRadius: '12px' } })
    } catch { toast.error('Download failed') }
  }

  async function downloadJson(id: string) {
    try {
      const res = await reportsApi.downloadJson(id)
      const url = URL.createObjectURL(new Blob([JSON.stringify(res.data, null, 2)], { type: 'application/json' }))
      const a = document.createElement('a'); a.href = url
      a.download = `nextest-report-${id}.json`; a.click()
      URL.revokeObjectURL(url)
    } catch { toast.error('Download failed') }
  }

  // Aggregate stats
  const totalReports = reports.length
  const totalTests = reports.reduce((s: number, r: any) => s + (parseInt(r.total_tests) || 0), 0)
  const totalPassed = reports.reduce((s: number, r: any) => s + (parseInt(r.passed) || 0), 0)
  const avgPassRate = totalTests > 0 ? Math.round(totalPassed / totalTests * 100) : 0

  return (
    <div className="space-y-6 animate-fade-up">

      {/* â”€â”€ Header â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #ff9f1c, #ff006e)' }} />
            <h1 className="font-display text-3xl tracking-[0.12em] text-white">REPORTS</h1>
          </div>
          <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">HTML & JSON test execution reports · Feature 18</p>
        </div>
      </div>

      {/* â”€â”€ Summary Stats â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {totalReports > 0 && (
        <div className="grid grid-cols-3 gap-4">
          {[
            { label: 'Total Reports', value: totalReports, color: '#3a86ff', icon: FileText },
            { label: 'Total Tests Run', value: totalTests, color: '#8338ec', icon: BarChart3 },
            { label: 'Avg Pass Rate', value: `${avgPassRate}%`, color: avgPassRate >= 80 ? '#2ed573' : avgPassRate >= 60 ? '#ffd32a' : '#ff4757', icon: TrendingUp },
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
      )}

      {/* â”€â”€ Reports Table â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="card overflow-hidden border-white/[8%]">
        <div className="px-6 py-4 border-b border-white/5 flex items-center justify-between"
          style={{ background: 'rgba(255,255,255,0.02)' }}>
          <div className="flex items-center gap-2">
            <FileText size={13} className="text-brand-200" />
            <span className="text-[11px] font-black tracking-[0.2em] text-white uppercase">All Reports</span>
          </div>
          <div className="flex items-center gap-1.5 text-[9px] font-mono text-slate-500">
            <Zap size={10} className="text-amber-400" />
            Downloadable HTML & JSON
          </div>
        </div>

        {isLoading ? (
          <div className="py-20 text-center">
            <div className="w-8 h-8 rounded-full border-2 border-brand-400 border-t-transparent animate-spin mx-auto mb-3" />
            <span className="text-sm text-slate-400 font-mono tracking-wider">Loading reports...</span>
          </div>
        ) : reports.length === 0 ? (
          <div className="py-24 text-center relative overflow-hidden">
            <div className="absolute inset-0 pointer-events-none"
              style={{ background: 'radial-gradient(ellipse at 50% 50%, rgba(255,159,28,0.06) 0%, transparent 60%)' }} />
            <TrendingUp size={36} className="mx-auto mb-4 text-brand-400/20 animate-float" />
            <p className="text-slate-400 font-mono text-sm mb-2 tracking-wider">No reports yet</p>
            <p className="text-slate-600 text-xs">Run a pipeline to generate your first HTML report</p>
          </div>
        ) : (
          <table className="w-full">
            <thead>
              <tr className="border-b border-white/5" style={{ background: 'rgba(255,255,255,0.015)' }}>
                {['Project', 'Framework', 'Total', 'Passed', 'Failed', 'Pass Rate', 'Date', 'Download'].map(h => (
                  <th key={h} className="px-5 py-3.5 text-left text-[9px] tracking-[0.2em] text-slate-500 font-black uppercase">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {reports.map((r: any) => {
                const total = parseInt(r.total_tests) || 0
                const passed = parseInt(r.passed) || 0
                const failed = parseInt(r.failed) || 0
                const pct = total > 0 ? Math.round(passed / total * 100) : 0
                const passColor = pct >= 80 ? '#2ed573' : pct >= 60 ? '#ffd32a' : '#ff4757'
                return (
                  <tr key={r.id} className="border-b border-white/[4%] hover:bg-white/[3%] transition-all group">
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2.5">
                        <div className="w-7 h-7 rounded-lg flex items-center justify-center text-sm font-black"
                          style={{ background: 'linear-gradient(135deg, rgba(131,56,236,0.25), rgba(0,210,255,0.15))', border: '1px solid rgba(131,56,236,0.3)' }}>
                          {(r.project_name || 'P').charAt(0)}
                        </div>
                        <span className="text-sm font-semibold text-slate-200 group-hover:text-white transition-colors">{r.project_name}</span>
                      </div>
                    </td>
                    <td className="px-5 py-4">
                      <span className="tag capitalize text-[9px]">{r.framework}</span>
                    </td>
                    <td className="px-5 py-4 font-mono text-xs text-slate-400 font-bold">{total}</td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-1.5">
                        <CheckCircle2 size={11} className="text-emerald-400" />
                        <span className="font-mono text-xs font-black text-emerald-400">{passed}</span>
                      </div>
                    </td>
                    <td className="px-5 py-4">
                      {failed > 0 ? (
                        <div className="flex items-center gap-1.5">
                          <XCircle size={11} className="text-red-400" />
                          <span className="font-mono text-xs font-black text-red-400">{failed}</span>
                        </div>
                      ) : <span className="text-slate-600 font-mono text-xs">—</span>}
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2">
                        <div className="w-14 progress-bar">
                          <div className="progress-fill" style={{ width: `${pct}%`, background: passColor }} />
                        </div>
                        <span className="font-mono text-xs font-black" style={{ color: passColor }}>{pct}%</span>
                      </div>
                    </td>
                    <td className="px-5 py-4 text-[10px] font-mono text-slate-500">
                      {formatDistanceToNow(new Date(r.created_at), { addSuffix: true })}
                    </td>
                    {/* Feature 18: Download HTML & JSON buttons */}
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-2">
                        <button onClick={() => downloadHtml(r.id, r.project_name)}
                          title="Download HTML Report"
                          className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[9px] font-bold border border-white/10 text-slate-400 hover:border-brand-200/40 hover:text-brand-200 hover:bg-brand-200/8 transition-all uppercase tracking-wider">
                          <FileText size={10} /> HTML
                        </button>
                        <button onClick={() => downloadJson(r.id)}
                          title="Download JSON"
                          className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[9px] font-bold border border-white/10 text-slate-400 hover:border-brand-400/40 hover:text-brand-400 hover:bg-brand-400/8 transition-all uppercase tracking-wider">
                          <Download size={10} /> JSON
                        </button>
                      </div>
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

