import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'
import { useState } from 'react'
import { authApi } from '../utils/api'
import toast from 'react-hot-toast'

export default function Login() {
  const navigate = useNavigate()
  const { login } = useAuthStore()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)

  function handleDemo() {
    login({ id: 'demo-user', name: 'Demo User', email: 'demo@nextest.ai', role: 'admin' }, 'demo-token')
    navigate('/')
  }

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault()
    setLoading(true)
    try {
      const res = await authApi.login(email, password)
      login(res.data.user, res.data.token)
      navigate('/')
    } catch {
      toast.error('Invalid credentials')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-surface-900 bg-grid-mesh flex items-center justify-center p-4 relative overflow-hidden">
      {/* Decorative background glows */}
      <div className="absolute top-1/4 left-1/4 w-96 h-96 bg-brand-200/20 rounded-full blur-[120px] mix-blend-screen pointer-events-none animate-float" />
      <div className="absolute bottom-1/4 right-1/4 w-96 h-96 bg-brand-400/20 rounded-full blur-[120px] mix-blend-screen pointer-events-none animate-float" style={{ animationDelay: '2s' }} />

      <div className="w-full max-w-md relative z-10 animate-fade-up">
        <div className="text-center mb-10">
          <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-brand-300 to-brand-500 flex items-center justify-center text-3xl mx-auto mb-6 shadow-[0_0_40px_rgba(131,56,236,0.5)] border border-white/20 animate-float">
            ⬡
          </div>
          <h1 className="font-display text-5xl tracking-[0.2em] text-white font-bold drop-shadow-[0_0_15px_rgba(255,255,255,0.3)]">NEXTEST</h1>
          <p className="font-mono text-[11px] text-brand-200 tracking-[0.3em] font-bold mt-3 uppercase">ANTIGRAVITY CORE</p>
        </div>

        <div className="card p-8 space-y-6 relative overflow-hidden">
          {/* Subtle card inner glow */}
          <div className="absolute inset-0 bg-gradient-to-br from-white/5 to-transparent pointer-events-none" />

          <form onSubmit={handleLogin} className="space-y-5 relative z-10">
            <div>
              <label className="label text-brand-200">Username / Email</label>
              <input className="input" type="email" placeholder="user@example.com" value={email} onChange={e => setEmail(e.target.value)} />
            </div>
            <div>
              <label className="label text-brand-200">Password</label>
              <input className="input" type="password" placeholder="••••••••" value={password} onChange={e => setPassword(e.target.value)} />
            </div>
            <button type="submit" disabled={loading} className="btn-primary w-full py-3.5 mt-2">
              {loading ? 'SIGNING IN...' : 'SIGN IN'}
            </button>
          </form>

          <div className="flex flex-col gap-3 relative z-10 pt-4">
            <button type="button" onClick={handleDemo} className="w-full py-3 rounded-xl font-black tracking-widest text-xs border border-brand-400/40 bg-brand-400/10 text-brand-200 hover:bg-brand-400/20 transition-colors">
              TRY DEMO
            </button>
            <button type="button" onClick={() => navigate('/register')} className="btn-secondary w-full py-3 tracking-widest text-[11px] font-bold">
              REGISTER
            </button>
            <button type="button" onClick={() => toast('Forgot password flow not yet implemented')} className="text-slate-400 hover:text-brand-200 text-[11px] font-mono tracking-widest text-center transition-colors">
              FORGOT PASSWORD?
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

