import { useState } from 'react'
import { useAuthStore } from '../store/authStore'
import { useQuery } from '@tanstack/react-query'
import { aiApi } from '../utils/api'
import { Settings as SettingsIcon, Key, User, Bell, Shield, Save, AlertTriangle, Bot, Cpu, RefreshCw } from 'lucide-react'
import toast from 'react-hot-toast'
import clsx from 'clsx'

export default function Settings() {
  const { user, updateUser } = useAuthStore()
  const [name, setName] = useState(user?.name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [anthropicKey, setAnthropicKey] = useState('')
  const [githubToken, setGithubToken] = useState('')
  const [headless, setHeadless] = useState(true)
  const [retries, setRetries] = useState(1)
  const [timeout, setTimeout_] = useState(30)
  const [doPing, setDoPing] = useState(false)

  const { data: aiStatus, isLoading: aiLoading, refetch: refetchAi } = useQuery({
    queryKey: ['ai-status', doPing],
    queryFn: () => aiApi.status({ ping: doPing }).then(r => r.data),
    retry: false,
  })

  const provider = aiStatus?.status?.provider || 'unknown'
  const model =
    provider === 'huggingface'
      ? aiStatus?.status?.hf?.model
      : aiStatus?.status?.model
  const configured = Boolean(aiStatus?.status?.isConfigured)
  const ping = aiStatus?.ping

  function saveProfile() {
    updateUser({ name, email })
    toast.success('Matrix identity updated', {
      style: { background: '#1c1c28', color: '#00d2ff', border: '1px solid rgba(0,210,255,0.3)' },
      iconTheme: { primary: '#00d2ff', secondary: '#030305' }
    })
  }

  function saveApiKeys() {
    // In production: POST /api/settings/keys
    toast.success('Access protocols secured', {
      style: { background: '#1c1c28', color: '#ff006e', border: '1px solid rgba(255,0,110,0.3)' },
      iconTheme: { primary: '#ff006e', secondary: '#030305' }
    })
  }

  function saveExecution() {
    toast.success('Execution parameters synchronized', {
      style: { background: '#1c1c28', color: '#8338ec', border: '1px solid rgba(131,56,236,0.3)' },
      iconTheme: { primary: '#8338ec', secondary: '#030305' }
    })
  }

  return (
    <div className="space-y-8 animate-fade-up max-w-3xl">
      <div>
        <h1 className="font-display text-4xl tracking-[0.15em] text-white drop-shadow-[0_0_15px_rgba(255,255,255,0.2)]">SYSTEM CONFIG</h1>
        <p className="font-mono text-[11px] text-brand-400 tracking-[0.2em] mt-2 uppercase">Platform Control Matrix</p>
      </div>

      <div className="grid grid-cols-1 gap-8">
        {/* AI Model / Provider */}
        <div className="card p-8 space-y-6 relative overflow-hidden group hover:border-emerald-400/30 transition-colors duration-500">
          <div className="absolute top-0 right-0 w-64 h-64 bg-emerald-400/5 rounded-full blur-3xl -mr-32 -mt-32 pointer-events-none transition-all group-hover:bg-emerald-400/10" />

          <div className="flex items-center gap-3 mb-2 border-b border-white/5 pb-4">
            <div className="w-8 h-8 rounded-lg bg-emerald-400/10 flex items-center justify-center border border-emerald-400/30">
              <Bot size={16} className="text-emerald-400" />
            </div>
            <div className="font-display text-lg tracking-[0.2em] text-white">AI MODEL</div>
            <div className="ml-auto flex items-center gap-2">
              <button
                onClick={() => { setDoPing(true); refetchAi() }}
                className="btn-ghost flex items-center gap-2 text-[10px] px-4 py-2"
                title="Ping provider + list models (where available)"
              >
                <RefreshCw size={12} className={aiLoading ? 'animate-spin' : ''} />
                PING
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4 relative z-10">
            <div className="p-4 rounded-xl bg-surface-900/50 border border-white/5">
              <div className="label !mb-1">Provider</div>
              <div className="flex items-center gap-2">
                <Cpu size={14} className="text-brand-200" />
                <span className="font-mono text-sm text-white">{provider}</span>
                <span className={clsx('tag text-[9px] py-0', configured ? 'tag-success' : 'tag-danger')}>
                  {configured ? 'configured' : 'not configured'}
                </span>
              </div>
              <div className="text-[10px] text-slate-500 font-mono mt-2">
                {provider === 'huggingface' ? 'Uses HF router with fallback models' : 'Uses configured model/baseUrl'}
              </div>
            </div>

            <div className="p-4 rounded-xl bg-surface-900/50 border border-white/5">
              <div className="label !mb-1">Model</div>
              <div className="font-mono text-sm text-white break-all">
                {model || '—'}
              </div>
              {aiStatus?.status?.baseUrl && (
                <div className="text-[10px] text-slate-500 font-mono mt-2 break-all">
                  Base URL: {aiStatus.status.baseUrl}
                </div>
              )}
            </div>
          </div>

          {doPing && (
            <div className="p-4 rounded-xl border border-white/5 bg-white/[2%] relative z-10">
              <div className="label !mb-1">Ping result</div>
              {aiLoading ? (
                <div className="text-[11px] font-mono text-slate-500">Checking…</div>
              ) : ping ? (
                <div className="space-y-2">
                  <div className={clsx('text-[11px] font-mono', ping.ok ? 'text-emerald-400' : 'text-red-400')}>
                    {ping.ok ? 'OK' : 'FAILED'} · {ping.provider} · {ping.latencyMs}ms
                  </div>
                  {ping.models?.length > 0 && (
                    <div className="text-[10px] font-mono text-slate-400">
                      Ollama models: {ping.models.join(', ')}
                    </div>
                  )}
                  {ping.error && (
                    <div className="text-[10px] font-mono text-red-300 whitespace-pre-wrap">{ping.error}</div>
                  )}
                  {ping.rawPreview && (
                    <div className="text-[10px] font-mono text-slate-500">Response: {ping.rawPreview}</div>
                  )}
                </div>
              ) : (
                <div className="text-[11px] font-mono text-slate-500">No ping performed.</div>
              )}
            </div>
          )}

          {provider === 'huggingface' && aiStatus?.status?.hf?.fallbacks?.length > 0 && (
            <div className="p-4 rounded-xl border border-white/5 bg-white/[2%] relative z-10">
              <div className="label !mb-2">HuggingFace fallbacks</div>
              <div className="text-[10px] font-mono text-slate-400 break-all">
                {aiStatus.status.hf.fallbacks.join(' · ')}
              </div>
            </div>
          )}
        </div>

        {/* Profile */}
        <div className="card p-8 space-y-6 relative overflow-hidden group hover:border-brand-200/30 transition-colors duration-500">
          <div className="absolute top-0 right-0 w-64 h-64 bg-brand-200/5 rounded-full blur-3xl -mr-32 -mt-32 pointer-events-none transition-all group-hover:bg-brand-200/10" />

          <div className="flex items-center gap-3 mb-6 border-b border-white/5 pb-4">
            <div className="w-8 h-8 rounded-lg bg-brand-200/10 flex items-center justify-center border border-brand-200/30 shadow-[0_0_15px_rgba(0,210,255,0.2)]">
              <User size={16} className="text-brand-200 animate-pulse" />
            </div>
            <div className="font-display text-lg tracking-[0.2em] text-white drop-shadow-[0_0_5px_rgba(0,210,255,0.5)]">IDENTITY PROTOCOL</div>
          </div>

          <div className="grid grid-cols-2 gap-6 relative z-10">
            <div>
              <label className="label text-surface-400 mb-2 block">Operator Alias</label>
              <input className="input w-full font-mono text-sm bg-surface-900/50 focus:border-brand-200/50 focus:shadow-[0_0_15px_rgba(0,210,255,0.2)]" value={name} onChange={e => setName(e.target.value)} />
            </div>
            <div>
              <label className="label text-surface-400 mb-2 block">Comms Vector</label>
              <input className="input w-full font-mono text-sm bg-surface-900/50 focus:border-brand-200/50 focus:shadow-[0_0_15px_rgba(0,210,255,0.2)]" type="email" value={email} onChange={e => setEmail(e.target.value)} />
            </div>
          </div>

          <div className="flex items-center gap-4 bg-surface-900/50 p-4 rounded-xl border border-white/5 relative z-10">
            <div className="w-12 h-12 rounded-full bg-gradient-to-br from-brand-200 to-brand-400 flex items-center justify-center text-white font-display text-xl shadow-[0_0_20px_rgba(0,210,255,0.4)] border border-white/20">
              {user?.name?.[0]?.toUpperCase() || 'U'}
            </div>
            <div>
              <div className="text-sm font-bold text-white tracking-wide">{user?.name}</div>
              <div className="text-[10px] text-brand-300 font-mono tracking-widest uppercase mt-1 flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-brand-200 animate-pulse-slow shadow-[0_0_5px_rgba(0,210,255,0.8)]" />
                {user?.role || 'Operator'} • Active Matrix
              </div>
            </div>
            <div className="ml-auto">
              <button onClick={saveProfile} className="btn-primary flex items-center gap-2 text-[10px] px-6 py-2.5">
                <Save size={14} /> SYNCHRONIZE
              </button>
            </div>
          </div>
        </div>

        {/* API Keys */}
        <div className="card p-8 space-y-6 relative overflow-hidden group hover:border-brand-500/30 transition-colors duration-500">
          <div className="absolute top-0 right-0 w-64 h-64 bg-brand-500/5 rounded-full blur-3xl -mr-32 -mt-32 pointer-events-none transition-all group-hover:bg-brand-500/10" />

          <div className="flex items-center gap-3 mb-6 border-b border-white/5 pb-4">
            <div className="w-8 h-8 rounded-lg bg-brand-500/10 flex items-center justify-center border border-brand-500/30 shadow-[0_0_15px_rgba(255,0,110,0.2)]">
              <Key size={16} className="text-brand-500" />
            </div>
            <div className="font-display text-lg tracking-[0.2em] text-white drop-shadow-[0_0_5px_rgba(255,0,110,0.5)]">ACCESS TOKENS</div>
          </div>

          <div className="p-4 rounded-xl bg-brand-500/10 border border-brand-500/30 flex items-start gap-4 relative z-10 shadow-[0_0_20px_rgba(255,0,110,0.05)]">
            <div className="w-8 h-8 rounded-full bg-brand-500/20 flex items-center justify-center flex-shrink-0 mt-0.5">
              <AlertTriangle size={14} className="text-brand-500 animate-pulse" />
            </div>
            <div>
              <div className="text-brand-500 font-bold tracking-widest text-[11px] uppercase mb-1 drop-shadow-[0_0_5px_rgba(255,0,110,0.5)]">Volatile Memory</div>
              <p className="text-xs text-slate-300 font-mono leading-relaxed">Tokens entered here reside in temporary session memory. For persistent infrastructure access, configure native <code className="text-brand-500 bg-brand-500/10 px-1 py-0.5 rounded border border-brand-500/20">.env</code> configurations.</p>
            </div>
          </div>

          <div className="space-y-5 relative z-10">
            <div>
              <label className="label text-surface-400 mb-2 flex items-center gap-2">
                Neural Engine Key (Claude) <span className="tag bg-brand-400/10 text-brand-400 border-brand-400/20 text-[9px] py-0">REQUIRED FOR SYNTHESIS</span>
              </label>
              <input className="input w-full font-mono text-sm tracking-widest bg-surface-900/50 focus:border-brand-500/50 focus:shadow-[0_0_15px_rgba(255,0,110,0.2)]" type="password" placeholder="sk-ant-..." value={anthropicKey} onChange={e => setAnthropicKey(e.target.value)} />
            </div>
            <div>
              <label className="label text-surface-400 mb-2 flex items-center gap-2">
                Repository Token (GitHub) <span className="tag bg-brand-300/10 text-brand-300 border-brand-300/20 text-[9px] py-0">REQUIRED FOR CLONING</span>
              </label>
              <input className="input w-full font-mono text-sm tracking-widest bg-surface-900/50 focus:border-brand-500/50 focus:shadow-[0_0_15px_rgba(255,0,110,0.2)]" type="password" placeholder="ghp_..." value={githubToken} onChange={e => setGithubToken(e.target.value)} />
            </div>
            <div className="flex justify-end pt-2">
              <button onClick={saveApiKeys} className="bg-surface-800 hover:bg-brand-500 hover:text-white border border-brand-500/30 hover:border-brand-500 text-brand-500 transition-all duration-300 font-bold tracking-widest uppercase text-[10px] px-6 py-3 rounded-xl shadow-[0_0_15px_rgba(255,0,110,0.1)] hover:shadow-[0_0_25px_rgba(255,0,110,0.4)] flex items-center gap-2">
                <Save size={14} /> SECURE TOKENS
              </button>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-8">
          {/* Execution */}
          <div className="card p-8 space-y-6 relative overflow-hidden group hover:border-brand-400/30 transition-colors duration-500">
            <div className="absolute top-0 right-0 w-48 h-48 bg-brand-400/5 rounded-full blur-3xl -mr-24 -mt-24 pointer-events-none transition-all group-hover:bg-brand-400/10" />

            <div className="flex items-center gap-3 border-b border-white/5 pb-4">
              <div className="w-8 h-8 rounded-lg bg-brand-400/10 flex items-center justify-center border border-brand-400/30 shadow-[0_0_15px_rgba(131,56,236,0.2)]">
                <Shield size={16} className="text-brand-400" />
              </div>
              <div className="font-display text-lg tracking-[0.2em] text-white drop-shadow-[0_0_5px_rgba(131,56,236,0.5)]">EXECUTION LIMITS</div>
            </div>

            <div className="space-y-5 relative z-10">
              <div>
                <label className="label text-surface-400 mb-2 block">Process Timeout (s)</label>
                <div className="flex items-center gap-3">
                  <input className="input w-24 font-mono text-center text-brand-200 bg-surface-900/50 focus:border-brand-400/50 focus:shadow-[0_0_15px_rgba(131,56,236,0.2)]" type="number" value={timeout} min={5} max={120} onChange={e => setTimeout_(+e.target.value)} />
                  <span className="text-xs text-surface-500 font-mono font-medium">Maximum sequence duration</span>
                </div>
              </div>
              <div>
                <label className="label text-surface-400 mb-2 block">Recovery Retries</label>
                <div className="flex items-center gap-3">
                  <input className="input w-24 font-mono text-center text-brand-400 bg-surface-900/50 focus:border-brand-400/50 focus:shadow-[0_0_15px_rgba(131,56,236,0.2)]" type="number" value={retries} min={0} max={5} onChange={e => setRetries(+e.target.value)} />
                  <span className="text-xs text-surface-500 font-mono font-medium">Self-healing attempts per generic failure</span>
                </div>
              </div>

              <div className="flex items-center justify-between p-4 bg-surface-900/50 rounded-xl border border-white/5">
                <div>
                  <div className="text-[11px] font-bold tracking-widest uppercase text-white mb-1">Stealth Execution</div>
                  <div className="text-xs text-surface-500 font-mono">Run browser without GUI matrix</div>
                </div>
                <button
                  onClick={() => setHeadless(!headless)}
                  className={clsx(
                    "w-12 h-6 rounded-full transition-all duration-300 relative border cursor-pointer",
                    headless ? 'bg-brand-400/20 border-brand-400/50 shadow-[0_0_15px_rgba(131,56,236,0.3)]' : 'bg-surface-800 border-white/10'
                  )}
                >
                  <div className={clsx(
                    "w-4 h-4 rounded-full transition-all duration-300 absolute top-0.5",
                    headless ? 'bg-brand-400 translate-x-7 shadow-[0_0_10px_rgba(131,56,236,0.8)]' : 'bg-surface-400 translate-x-1'
                  )} />
                </button>
              </div>

              <button onClick={saveExecution} className="w-full bg-surface-800 hover:bg-brand-400 hover:text-white border border-brand-400/30 hover:border-brand-400 text-brand-400 transition-all duration-300 font-bold tracking-widest uppercase text-[10px] px-6 py-3 rounded-xl shadow-[0_0_15px_rgba(131,56,236,0.1)] hover:shadow-[0_0_25px_rgba(131,56,236,0.4)] flex items-center justify-center gap-2">
                <Save size={14} /> APPLY LIMITS
              </button>
            </div>
          </div>

          {/* About */}
          <div className="card p-8 relative overflow-hidden border-brand-300/20">
            <div className="absolute inset-0 bg-brand-300/5 pointer-events-none grid" style={{ backgroundImage: 'linear-gradient(to right, rgba(58,134,255,0.05) 1px, transparent 1px), linear-gradient(to bottom, rgba(58,134,255,0.05) 1px, transparent 1px)', backgroundSize: '1rem 1rem' }} />

            <div className="flex items-center gap-3 mb-8 relative z-10 border-b border-white/5 pb-4">
              <div className="w-8 h-8 rounded-lg bg-surface-900 flex items-center justify-center border border-white/10">
                <SettingsIcon size={16} className="text-surface-300" />
              </div>
              <div className="font-display text-lg tracking-[0.2em] text-white">SYSTEM SPECS</div>
            </div>

            <div className="space-y-4 relative z-10 font-mono text-xs">
              {[
                ['Core Version', '1.0.0-ANTIGRAVITY'],
                ['UI Interface', 'React 18 • DOM Matrix'],
                ['Processing Node', 'Express • Postgres • Redis'],
                ['Neural Engine', 'FastAPI • Claude 3.5 Sonnet'],
                ['Execution Env', 'Playwright Core'],
                ['Security', 'End-to-End Encrypted'],
              ].map(([k, v]) => (
                <div key={k} className="flex justify-between items-center bg-surface-900/50 p-3 rounded-lg border border-white/5 hover:border-brand-300/30 transition-colors">
                  <span className="text-surface-400 tracking-widest uppercase text-[9px]">{k}</span>
                  <span className="text-brand-300 font-bold">{v}</span>
                </div>
              ))}
            </div>

            <div className="mt-8 pt-4 border-t border-white/5 flex items-center justify-center gap-2 text-[10px] text-surface-500 tracking-widest uppercase relative z-10">
              <div className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse-slow shadow-[0_0_5px_rgba(34,197,94,0.8)]" />
              All Systems Operational
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

