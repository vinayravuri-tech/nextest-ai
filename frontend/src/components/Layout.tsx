import { Outlet, NavLink, useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'
import { useProjectStore } from '../store/projectStore'
import {
  LayoutDashboard, FileText, Settings, LogOut, Plus,
  ChevronRight, Activity, Zap, Bot, Cpu, Sparkles, Radio, Search, GitPullRequest
} from 'lucide-react'
import clsx from 'clsx'

const NAV = [
  { to: '/', icon: LayoutDashboard, label: 'Dashboard', badge: null },
  { to: '/explore', icon: Search, label: 'Explore', badge: null },
  { to: '/import', icon: GitPullRequest, label: 'Import cases', badge: null },
  { to: '/reports', icon: FileText, label: 'Reports', badge: null },
  { to: '/settings', icon: Settings, label: 'Settings', badge: null },
]

const FEATURE_PHASES = [
  { icon: '⬡', label: 'CRAWL', color: '#00d2ff' },
  { icon: '◈', label: 'ANALYZE', color: '#3a86ff' },
  { icon: '⬢', label: 'GENERATE', color: '#8338ec' },
  { icon: '▶', label: 'EXECUTE', color: '#ff006e' },
  { icon: '◉', label: 'REPORT', color: '#ff9f1c' },
]

export default function Layout() {
  const { user, logout } = useAuthStore()
  const { projects, isRunning } = useProjectStore()
  const navigate = useNavigate()

  return (
    <div className="flex h-screen overflow-hidden bg-surface-900 bg-grid-mesh">
      {/* â”€â”€ Premium Sidebar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <aside className="w-64 flex-shrink-0 flex flex-col border-r border-white/5 z-20 relative overflow-hidden"
        style={{ background: 'linear-gradient(180deg, rgba(10,10,20,0.98) 0%, rgba(6,6,15,0.99) 100%)' }}>

        {/* Sidebar aurora glow */}
        <div className="absolute top-0 left-0 w-64 h-64 pointer-events-none"
          style={{ background: 'radial-gradient(ellipse at 30% 0%, rgba(131,56,236,0.12) 0%, transparent 70%)' }} />
        <div className="absolute bottom-0 right-0 w-48 h-48 pointer-events-none"
          style={{ background: 'radial-gradient(ellipse at 70% 100%, rgba(0,210,255,0.08) 0%, transparent 70%)' }} />

        {/* Logo */}
        <div className="h-20 flex items-center gap-3.5 px-5 border-b border-white/5 relative z-10">
          <div className="relative">
            <div className="w-10 h-10 rounded-xl flex items-center justify-center text-white font-black text-xl relative z-10"
              style={{
                background: 'linear-gradient(135deg, #8338ec 0%, #3a86ff 60%, #00d2ff 100%)',
                boxShadow: '0 0 20px rgba(131,56,236,0.5), 0 4px 15px rgba(0,0,0,0.3)',
              }}>
              ⬡
            </div>
            {isRunning && (
              <div className="absolute -top-1 -right-1 w-3 h-3 rounded-full bg-emerald-400 border-2 border-surface-900 animate-pulse" />
            )}
          </div>
          <div className="flex-1">
            <div className="font-display text-xl tracking-[0.2em] text-white leading-none">NEXTEST</div>
            <div className="text-[9px] text-brand-400/80 tracking-[0.25em] font-bold mt-0.5 uppercase">AI Testing Agent</div>
          </div>
        </div>

        {/* 20+ Features badge strip */}
        <div className="px-4 py-3 border-b border-white/5 relative z-10">
          <div className="flex items-center gap-1.5 mb-2.5">
            <Sparkles size={10} className="text-amber-400" />
            <span className="text-[9px] font-black tracking-[0.2em] text-amber-400/70 uppercase">20+ AI Features Active</span>
          </div>
          <div className="flex gap-1 flex-wrap">
            {FEATURE_PHASES.map(p => (
              <div key={p.label} className="flex items-center gap-1 px-1.5 py-0.5 rounded border border-white/5 bg-white/[3%]"
                style={{ borderColor: p.color + '25', backgroundColor: p.color + '10' }}>
                <span className="text-[8px]" style={{ color: p.color }}>{p.icon}</span>
                <span className="text-[7px] font-black tracking-wider" style={{ color: p.color + 'cc' }}>{p.label}</span>
              </div>
            ))}
          </div>
        </div>

        {/* New Project CTA */}
        <div className="px-4 py-3 border-b border-white/5 relative z-10">
          <button
            onClick={() => navigate('/projects/new')}
            className="btn-primary w-full flex items-center justify-center gap-2 py-2.5 text-xs"
          >
            <Plus size={14} />
            <span className="font-black tracking-widest">NEW PROJECT</span>
          </button>
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto p-3 space-y-0.5 relative z-10">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.to === '/'}
              className={({ isActive }) => clsx('nav-link', isActive && 'nav-link-active')}
            >
              <n.icon size={16} className="flex-shrink-0" />
              <span className="tracking-wide text-sm">{n.label}</span>
            </NavLink>
          ))}

          {/* Projects list */}
          {projects.length > 0 && (
            <div className="pt-5">
              <div className="section-header px-4 text-[9px]">Projects</div>
              {projects.slice(0, 8).map((p) => (
                <NavLink
                  key={p.id}
                  to={`/projects/${p.id}`}
                  className={({ isActive }) => clsx('nav-link text-xs py-2', isActive && 'nav-link-active')}
                >
                  <div className="w-6 h-6 rounded-lg flex items-center justify-center text-[11px] font-black flex-shrink-0"
                    style={{ background: 'linear-gradient(135deg, rgba(131,56,236,0.3), rgba(0,210,255,0.2))', borderColor: 'rgba(131,56,236,0.3)', border: '1px solid' }}>
                    {p.name.charAt(0)}
                  </div>
                  <span className="truncate">{p.name}</span>
                  {(p.status === 'executing' || p.status === 'analyzing') ? (
                    <Activity size={11} className="ml-auto text-brand-200 animate-pulse flex-shrink-0" />
                  ) : p.status === 'done' ? (
                    <div className="ml-auto w-1.5 h-1.5 rounded-full bg-emerald-400 flex-shrink-0" />
                  ) : (
                    <ChevronRight size={11} className="ml-auto opacity-30 flex-shrink-0" />
                  )}
                </NavLink>
              ))}
            </div>
          )}
        </nav>

        {/* Status indicator */}
        <div className="px-4 py-2 border-t border-white/5 relative z-10">
          <div className="flex items-center gap-2 px-3 py-2 rounded-xl" style={{ background: 'rgba(0,210,255,0.05)', border: '1px solid rgba(0,210,255,0.1)' }}>
            <Radio size={11} className="text-brand-200 flex-shrink-0" />
            <div className="flex-1 min-w-0">
              <div className="text-[9px] font-black tracking-[0.15em] text-brand-200 uppercase">AI Engine</div>
              <div className="text-[8px] text-emerald-400 font-bold tracking-wider">● Online</div>
            </div>
            {isRunning && (
              <div className="flex items-center gap-1">
                <div className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
                <span className="text-[8px] text-amber-400 font-bold tracking-wider">ACTIVE</span>
              </div>
            )}
          </div>
        </div>

        {/* User */}
        <div className="p-4 border-t border-white/5 relative z-10">
          <div className="flex items-center gap-3 mb-3 px-1">
            <div className="w-9 h-9 rounded-xl flex items-center justify-center text-white text-sm font-black flex-shrink-0"
              style={{ background: 'linear-gradient(135deg, rgba(131,56,236,0.4), rgba(0,210,255,0.3))', border: '1px solid rgba(255,255,255,0.1)' }}>
              {user?.name?.[0]?.toUpperCase() ?? 'U'}
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-xs font-semibold text-white truncate">{user?.name ?? 'User'}</div>
              <div className="text-[10px] text-brand-200/60 truncate font-mono">{user?.email ?? ''}</div>
            </div>
          </div>
          <button onClick={() => { logout() }}
            className="w-full flex items-center justify-center gap-2 py-2 rounded-xl text-[10px] font-bold tracking-widest text-slate-500 hover:text-red-400 transition-colors border border-transparent hover:border-red-400/20 hover:bg-red-400/5 uppercase">
            <LogOut size={13} /> Sign Out
          </button>
        </div>
      </aside>

      {/* â”€â”€ Main Content â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <main className="flex-1 overflow-y-auto relative z-10 flex flex-col">
        {/* Top bar */}
        <div className="h-14 border-b border-white/5 flex items-center px-8 gap-4 sticky top-0 z-10 backdrop-blur-xl"
          style={{ background: 'rgba(3,3,8,0.85)' }}>
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg flex items-center justify-center"
              style={{ background: 'linear-gradient(135deg, rgba(0,210,255,0.15), rgba(131,56,236,0.1))', border: '1px solid rgba(0,210,255,0.2)' }}>
              <Cpu size={13} className="text-brand-200" />
            </div>
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] font-bold text-slate-400 tracking-[0.15em] uppercase">Nextest</span>
              <span className="text-brand-400/40 mx-1">Â·</span>
              <span className="text-[11px] font-bold text-emerald-400/80 tracking-wider">Platform Engine</span>
            </div>
          </div>

          <div className="ml-auto flex items-center gap-3">
            {isRunning && (
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-full border border-amber-500/30 bg-amber-500/10">
                <div className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
                <span className="text-[10px] font-bold text-amber-400 tracking-widest uppercase">Pipeline Active</span>
              </div>
            )}
            <div className="px-3 py-1.5 rounded-full border border-white/[8%] bg-white/[3%] text-[10px] text-slate-400 font-mono tracking-wider">
              {projects.length} projects
            </div>
            <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-emerald-500/20 bg-emerald-500/8">
              <Bot size={11} className="text-emerald-400" />
              <span className="text-[10px] font-bold text-emerald-400 tracking-wider">AI ONLINE</span>
            </div>
          </div>
        </div>

        <div className="flex-1 p-8 max-w-7xl mx-auto w-full">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

