import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'
import { useState } from 'react'
import { authApi } from '../utils/api'
import toast from 'react-hot-toast'

export default function Register() {
    const navigate = useNavigate()
    const { login } = useAuthStore()
    const [name, setName] = useState('')
    const [email, setEmail] = useState('')
    const [password, setPassword] = useState('')
    const [loading, setLoading] = useState(false)

    async function handleRegister(e: React.FormEvent) {
        e.preventDefault()
        if (!name || !email || !password) return toast.error('All fields are required')
        setLoading(true)
        try {
            const res = await authApi.register(name, email, password)
            login(res.data.user, res.data.token)
            toast.success('Account created successfully')
            navigate('/')
        } catch (err: any) {
            toast.error(err.response?.data?.error || 'Registration failed')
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

                    <form onSubmit={handleRegister} className="space-y-5 relative z-10">
                        <div>
                            <label className="label text-brand-200">Name</label>
                            <input className="input" type="text" placeholder="John Doe" value={name} onChange={e => setName(e.target.value)} />
                        </div>
                        <div>
                            <label className="label text-brand-200">Username / Email</label>
                            <input className="input" type="email" placeholder="user@example.com" value={email} onChange={e => setEmail(e.target.value)} />
                        </div>
                        <div>
                            <label className="label text-brand-200">Password</label>
                            <input className="input" type="password" placeholder="••••••••" value={password} onChange={e => setPassword(e.target.value)} />
                        </div>
                        <button type="submit" disabled={loading} className="btn-primary w-full py-3.5 mt-2">
                            {loading ? 'REGISTERING...' : 'REGISTER'}
                        </button>
                    </form>

                    <div className="flex items-center gap-4 relative z-10">
                        <div className="flex-1 border-t border-white/10" />
                        <span className="text-brand-400 font-mono text-[10px] tracking-widest uppercase">Or</span>
                        <div className="flex-1 border-t border-white/10" />
                    </div>

                    <button onClick={() => navigate('/login')} className="btn-secondary w-full py-3 tracking-widest text-[11px] font-bold relative z-10">
                        SIGN IN
                    </button>
                </div>
            </div>
        </div>
    )
}
