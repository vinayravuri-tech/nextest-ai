import { useParams, Link } from 'react-router-dom'
import { Image, Camera, ChevronRight, AlertCircle } from 'lucide-react'

export default function VisualRegression() {
  const { id } = useParams<{ id: string }>()

  return (
    <div className="space-y-6 animate-fade-up">
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #ff006e, #ff9f1c)' }} />
            <h1 className="font-display text-2xl tracking-[0.1em] text-white">VISUAL REGRESSION</h1>
          </div>
          <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">Compare screenshots and detect UI drift · Feature placeholder</p>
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
            <p className="text-xs text-slate-400 mt-0.5">Visual regression APIs: save baseline, run visual test. API: /api/visual/baseline, /api/visual/test</p>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <Camera size={16} className="text-brand-200" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Save baseline</span>
            </div>
            <p className="text-[11px] text-slate-500">Capture and save a baseline screenshot for a test.</p>
          </div>
          <div className="p-5 rounded-xl border border-white/5 bg-white/[2%]">
            <div className="flex items-center gap-2 mb-2">
              <Image size={16} className="text-brand-400" />
              <span className="text-xs font-black tracking-wider text-white uppercase">Run visual test</span>
            </div>
            <p className="text-[11px] text-slate-500">Compare current screenshot to baseline and report diff.</p>
          </div>
        </div>
      </div>
    </div>
  )
}
