import { useParams, Link } from 'react-router-dom'
import { FileText, ListChecks, Shield, Target, AlertCircle, ChevronRight } from 'lucide-react'

export default function RequirementsAnalysis() {
  const { id } = useParams<{ id: string }>()

  return (
    <div className="space-y-6 animate-fade-up">
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #3a86ff, #8338ec)' }} />
            <h1 className="font-display text-2xl tracking-[0.1em] text-white">REQUIREMENTS ANALYSIS</h1>
          </div>
          <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">AI-powered requirement parsing and test scenarios · Feature placeholder</p>
        </div>
        <Link to={`/projects/${id}`} className="btn-ghost flex items-center gap-1.5 text-xs py-2">
          Back to project <ChevronRight size={12} />
        </Link>
      </div>

      <div className="card p-8 space-y-6">
        <div className="flex items-center gap-3 p-4 rounded-xl border border-amber-500/20 bg-amber-500/5">
          <AlertCircle size={20} className="text-amber-400 flex-shrink-0" />
          <div>
            <p className="text-sm font-bold text-amber-200">Feature not yet wired</p>
            <p className="text-xs text-slate-400 mt-0.5">APIs: analyze, scenarios, risk, acceptance-criteria. API: /api/requirements/*</p>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <FileText size={16} className="text-brand-200" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Analyze requirement</span>
            </div>
            <p className="text-[11px] text-slate-500">Paste a requirement; get structured analysis and test types.</p>
          </div>
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <ListChecks size={16} className="text-brand-200" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Extract scenarios</span>
            </div>
            <p className="text-[11px] text-slate-500">Generate test scenarios from natural language requirement.</p>
          </div>
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <Shield size={16} className="text-brand-400" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Assess risk</span>
            </div>
            <p className="text-[11px] text-slate-500">Get risk level and critical areas for a requirement.</p>
          </div>
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <Target size={16} className="text-brand-400" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Acceptance criteria</span>
            </div>
            <p className="text-[11px] text-slate-500">Generate acceptance criteria from requirement text.</p>
          </div>
        </div>
      </div>
    </div>
  )
}
