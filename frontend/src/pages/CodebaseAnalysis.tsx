import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { codebaseApi } from '../utils/api'
import { Code, GitBranch, Layers, AlertTriangle, CheckCircle, Zap, FileCode, ArrowRight } from 'lucide-react'
import clsx from 'clsx'

interface AnalysisResult {
  summary: {
    totalFiles: number
    frameworks: string[]
    languages: string[]
    coverage: number
    missingCoverage: string[]
    apiEndpoints: number
    components: number
    userFlows: string[]
  }
  files: Array<{
    path: string
    type: 'component' | 'page' | 'api' | 'service' | 'hook' | 'util'
    coverage: number
    testable: boolean
    suggestedTests: string[]
    existingTests?: string[]
  }>
  continuationCode?: {
    filePath: string
    code: string
    reasoning: string
  }[]
}

const MOCK_ANALYSIS: AnalysisResult = {
  summary: {
    totalFiles: 47,
    frameworks: ['React 18', 'Node.js + Express', 'PostgreSQL'],
    languages: ['TypeScript', 'JavaScript', 'CSS'],
    coverage: 32,
    missingCoverage: ['Checkout flow', 'User settings', 'Admin panel', 'API error states'],
    apiEndpoints: 23,
    components: 31,
    userFlows: ['Login/Register', 'Product Browse', 'Cart & Checkout', 'User Profile', 'Admin Dashboard'],
  },
  files: [
    {
      path: 'src/pages/Login.tsx', type: 'page', coverage: 80, testable: true,
      suggestedTests: ['Valid login', 'Invalid credentials', 'Password reset', 'Remember me'],
      existingTests: ['Basic login', 'Logout']
    },
    {
      path: 'src/pages/Checkout.tsx', type: 'page', coverage: 0, testable: true,
      suggestedTests: ['Add to cart', 'Apply coupon', 'Payment flow', 'Order confirmation', 'Out of stock']
    },
    {
      path: 'src/components/ProductCard.tsx', type: 'component', coverage: 45, testable: true,
      suggestedTests: ['Renders product data', 'Add to cart click', 'Wishlist toggle', 'Price display']
    },
    {
      path: 'src/api/routes/orders.js', type: 'api', coverage: 10, testable: true,
      suggestedTests: ['POST /orders success', 'POST /orders invalid data', 'GET /orders/:id', 'Authorization check']
    },
    {
      path: 'src/hooks/useAuth.ts', type: 'hook', coverage: 60, testable: true,
      suggestedTests: ['Token refresh', 'Logout clears state', 'Auth persistence']
    },
  ],
  continuationCode: [
    {
      filePath: 'tests/checkout.spec.ts',
      reasoning: 'Checkout page has 0% test coverage. Generated full test suite matching your Playwright patterns.',
      code: `import { test, expect } from '@playwright/test'
import { CheckoutPage } from '../pages/CheckoutPage'
import { ProductPage } from '../pages/ProductPage'

test.describe('🛒 Checkout Flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/products')
    const product = new ProductPage(page)
    await product.addToCart('product-1')
  })

  test('TC-011: Complete checkout with valid card', async ({ page }) => {
    const checkout = new CheckoutPage(page)
    await checkout.navigate()
    await checkout.fillShipping({
      name: 'Jane Doe', address: '123 Main St',
      city: 'Austin', zip: '73301',
    })
    await checkout.fillPayment({ card: '4242424242424242', exp: '12/26', cvv: '123' })
    await checkout.submit()
    await expect(page.locator('[data-testid="order-confirm"]')).toBeVisible()
  })

  test('TC-012: Apply valid coupon code', async ({ page }) => {
    const checkout = new CheckoutPage(page)
    await checkout.navigate()
    await checkout.applyCoupon('SAVE20')
    const discount = page.locator('[data-testid="discount-amount"]')
    await expect(discount).toBeVisible()
    await expect(discount).toContainText('20%')
  })

  test('TC-013: Out-of-stock item shows error', async ({ page }) => {
    await page.goto('/products/out-of-stock-item')
    const addBtn = page.locator('[data-testid="add-to-cart"]')
    await expect(addBtn).toBeDisabled()
  })
})`,
    },
  ],
}

export default function CodebaseAnalysis() {
  const { id } = useParams<{ id: string }>()
  const [activeFile, setActiveFile] = useState<string | null>(null)
  const [tab, setTab] = useState<'overview' | 'files' | 'continuation'>('overview')

  const { data: analysis = MOCK_ANALYSIS, isLoading } = useQuery<AnalysisResult>({
    queryKey: ['codebase-analysis', id],
    queryFn: () => codebaseApi.getAnalysis(id!).then(r => r.data),
    retry: false,
    initialData: MOCK_ANALYSIS,
  })

  const coveragePct = analysis.summary.coverage

  return (
    <div className="space-y-8 animate-fade-up">
      <div>
        <h1 className="font-display text-4xl tracking-[0.15em] text-white drop-shadow-[0_0_15px_rgba(255,255,255,0.2)]">SOURCE MATRIX</h1>
        <p className="font-mono text-[11px] text-brand-400 tracking-[0.2em] mt-2 uppercase">Deep Neural Analysis</p>
      </div>

      {/* Coverage summary */}
      <div className="grid grid-cols-4 gap-6">
        {[
          { label: 'NODES SCANNED', value: analysis.summary.totalFiles, icon: FileCode, color: 'text-brand-300', glow: 'hover:shadow-[0_10px_40px_-10px_rgba(58,134,255,0.3)]' },
          { label: 'API ENDPOINTS', value: analysis.summary.apiEndpoints, icon: Layers, color: 'text-brand-400', glow: 'hover:shadow-[0_10px_40px_-10px_rgba(131,56,236,0.3)]' },
          { label: 'COMPONENTS', value: analysis.summary.components, icon: Code, color: 'text-brand-200', glow: 'hover:shadow-[0_10px_40px_-10px_rgba(0,210,255,0.3)]' },
          {
            label: 'TEST COVERAGE', value: `${coveragePct}%`, icon: CheckCircle,
            color: coveragePct > 70 ? 'text-brand-200' : coveragePct > 40 ? 'text-brand-400' : 'text-brand-500', glow: 'hover:shadow-[0_10px_40px_-10px_rgba(255,0,110,0.3)]'
          },
        ].map(s => (
          <div key={s.label} className={clsx("stat-card group relative overflow-hidden", s.glow)}>
            <div className="absolute top-0 right-0 w-32 h-32 bg-white/5 rounded-full blur-3xl -mr-10 -mt-10 pointer-events-none transition-all group-hover:bg-white/10" />
            <div className="flex items-center justify-between relative z-10 p-1">
              <span className="label text-surface-400 group-hover:text-white transition-colors">{s.label}</span>
              <div className={clsx("w-8 h-8 rounded-full flex items-center justify-center bg-white/5 group-hover:scale-110 group-hover:bg-white/10 transition-all", s.color)}>
                <s.icon size={15} />
              </div>
            </div>
            <div className={clsx(`font-display text-5xl tracking-widest mt-2 relative z-10 p-1`, s.color, `drop-shadow-[0_0_15px_currentColor]`)}>
              {s.value}
            </div>
          </div>
        ))}
      </div>

      {/* Missing coverage alert */}
      <div className="card relative overflow-hidden border-brand-500/30">
        <div className="absolute inset-0 bg-brand-500/5 animate-pulse-slow pointer-events-none" />
        <div className="absolute top-0 left-0 w-1 h-full bg-brand-500 shadow-[0_0_15px_rgba(255,0,110,0.8)]" />
        <div className="p-5 flex items-start gap-4 relative z-10">
          <div className="w-10 h-10 rounded-full bg-brand-500/10 flex items-center justify-center border border-brand-500/30 shadow-[0_0_15px_rgba(255,0,110,0.2)] flex-shrink-0 mt-1">
            <AlertTriangle size={18} className="text-brand-500 animate-pulse" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-widest text-brand-500 uppercase mb-2">Coverage Vulnerabilities Detected</div>
            <div className="text-xs text-slate-300 font-mono leading-relaxed">
              Neural Network flagged untested sectors:
              <div className="flex flex-wrap gap-2 mt-3">
                {analysis.summary.missingCoverage.map((m, i) => (
                  <span key={i} className="inline-flex items-center px-3 py-1 rounded bg-brand-500/10 border border-brand-500/30 text-brand-500 text-[10px] font-bold tracking-widest uppercase shadow-[0_0_10px_rgba(255,0,110,0.1)]">
                    {m}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="card overflow-hidden border-white/10">
        <div className="flex border-b border-white/5 bg-surface-900/40">
          {([['overview', 'Neural Overview'], ['files', 'Node Analysis'], ['continuation', 'AI Synthesis']] as const).map(([id, label]) => (
            <button key={id} onClick={() => setTab(id)}
              className={clsx(
                'px-8 py-4 text-[11px] font-bold tracking-[0.2em] transition-all uppercase relative before:absolute before:inset-x-0 before:bottom-0 before:h-0.5 before:transition-all before:duration-300',
                tab === id ? 'text-brand-200 before:bg-brand-200 before:shadow-[0_0_10px_rgba(0,210,255,0.8)] bg-white/5' : 'text-surface-400 before:bg-transparent hover:text-white hover:bg-white/5',
              )}>
              {label}
            </button>
          ))}
        </div>

        <div className="p-8">
          {/* Overview */}
          {tab === 'overview' && (
            <div className="grid grid-cols-2 gap-10">
              <div className="space-y-8">
                <div>
                  <div className="label text-surface-400 mb-4 flex items-center gap-2"><Layers size={14} /> DETECTED STACK</div>
                  <div className="space-y-3">
                    {analysis.summary.frameworks.map(f => (
                      <div key={f} className="flex items-center gap-3 text-sm font-medium text-slate-200 bg-surface-800/50 p-3 rounded-lg border border-white/5 hover:border-brand-200/30 transition-colors">
                        <span className="w-2.5 h-2.5 rounded-full bg-brand-200 shadow-[0_0_8px_rgba(0,210,255,0.8)] animate-pulse" />{f}
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="label text-surface-400 mb-4 flex items-center gap-2"><Code size={14} /> LANGUAGES</div>
                  <div className="flex flex-wrap gap-3">
                    {analysis.summary.languages.map(l => (
                      <span key={l} className="tag bg-brand-400/10 border-brand-400/20 text-brand-400 text-xs px-3 py-1.5 shadow-[0_0_10px_rgba(131,56,236,0.1)] hover:bg-brand-400/20 transition-colors">{l}</span>
                    ))}
                  </div>
                </div>
              </div>
              <div>
                <div className="label text-surface-400 mb-4 flex items-center gap-2"><GitBranch size={14} /> USER FLOWS DETECTED</div>
                <div className="space-y-3">
                  {analysis.summary.userFlows.map(flow => (
                    <div key={flow} className="flex items-center gap-3 text-sm bg-surface-800/50 p-3 rounded-lg border border-white/5 group hover:border-brand-300/30 hover:bg-brand-300/5 transition-all">
                      <div className="w-6 h-6 rounded-md bg-surface-900 flex items-center justify-center border border-white/10 group-hover:border-brand-300/30 transition-colors">
                        <ArrowRight size={12} className="text-brand-300 transform group-hover:translate-x-1 transition-transform" />
                      </div>
                      <span className="text-slate-200 font-medium group-hover:text-white transition-colors">{flow}</span>
                      <span className="tag bg-brand-200/10 border-brand-200/20 text-brand-200 ml-auto text-[10px] tracking-widest uppercase shadow-[0_0_10px_rgba(0,210,255,0.1)]">Auto-mapped</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* File analysis */}
          {tab === 'files' && (
            <div className="space-y-3">
              {analysis.files.map(f => (
                <div key={f.path}
                  className={clsx(
                    'rounded-xl border p-5 cursor-pointer transition-all duration-300',
                    activeFile === f.path ? 'border-brand-200/50 bg-brand-200/5 shadow-[0_0_20px_rgba(0,210,255,0.05)]' : 'border-white/5 bg-surface-800/30 hover:bg-surface-800/80 hover:border-white/10',
                  )}
                  onClick={() => setActiveFile(activeFile === f.path ? null : f.path)}>
                  <div className="flex items-center gap-4">
                    <div className={clsx("w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0 transition-colors", activeFile === f.path ? "bg-brand-200/20 border-brand-200/30 border shadow-[0_0_15px_rgba(0,210,255,0.2)]" : "bg-surface-900 border border-white/5")}>
                      <FileCode size={16} className={activeFile === f.path ? "text-brand-200 animate-pulse" : "text-surface-400"} />
                    </div>
                    <div className="flex-1">
                      <span className="font-mono text-sm font-bold text-white mb-1 block">{f.path}</span>
                      <span className={clsx('tag text-[10px] uppercase tracking-widest border',
                        f.type === 'page' ? 'bg-brand-300/10 text-brand-300 border-brand-300/20' :
                          f.type === 'component' ? 'bg-brand-400/10 text-brand-400 border-brand-400/20' :
                            f.type === 'api' ? 'bg-brand-500/10 text-brand-500 border-brand-500/20' :
                              'bg-surface-700/50 text-slate-400 border-surface-600'
                      )}>{f.type}</span>
                    </div>

                    <div className="w-48 px-4 border-l border-white/5">
                      <div className="flex justify-between text-[11px] mb-2 font-mono tracking-widest uppercase">
                        <span className="text-surface-400">Coverage</span>
                        <span className={clsx("font-bold", f.coverage > 70 ? 'text-brand-200 drop-shadow-[0_0_5px_rgba(0,210,255,0.8)]' : f.coverage > 30 ? 'text-brand-400' : 'text-brand-500')}>
                          {f.coverage}%
                        </span>
                      </div>
                      <div className="h-1.5 bg-surface-900 rounded-full overflow-hidden border border-white/5">
                        <div className="h-full rounded-full transition-all duration-1000 ease-out"
                          style={{ width: `${f.coverage}%`, background: f.coverage > 70 ? '#00d2ff' : f.coverage > 30 ? '#8338ec' : '#ff006e', boxShadow: `0 0 10px ${f.coverage > 70 ? '#00d2ff' : f.coverage > 30 ? '#8338ec' : '#ff006e'}` }} />
                      </div>
                    </div>
                  </div>
                  {activeFile === f.path && (
                    <div className="mt-6 pt-6 border-t border-white/5 grid grid-cols-2 gap-8 animate-fade-up">
                      <div className="bg-surface-900/50 rounded-xl p-5 border border-white/5">
                        <div className="text-brand-400 font-bold tracking-widest uppercase text-xs mb-4 flex items-center gap-2">
                          <Zap size={14} className="animate-pulse" /> SYNTHESIZED MATRICES
                        </div>
                        <div className="space-y-2">
                          {f.suggestedTests.map(t => (
                            <div key={t} className="flex items-start gap-3 text-slate-300 text-sm font-mono bg-white/5 p-2 rounded">
                              <span className="text-brand-400 mt-0.5 opacity-50">▹</span>{t}
                            </div>
                          ))}
                        </div>
                      </div>
                      {f.existingTests && f.existingTests.length > 0 && (
                        <div className="bg-surface-900/50 rounded-xl p-5 border border-white/5">
                          <div className="text-brand-200 font-bold tracking-widest uppercase text-xs mb-4 flex items-center gap-2">
                            <CheckCircle size={14} /> VERIFIED MATRICES
                          </div>
                          <div className="space-y-2">
                            {f.existingTests.map(t => (
                              <div key={t} className="flex items-start gap-3 text-slate-400 text-sm font-mono bg-white/5 p-2 rounded">
                                <span className="text-brand-200 mt-0.5 opacity-50">✓</span>{t}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Continuation code */}
          {tab === 'continuation' && (
            <div className="space-y-6">
              <div className="flex items-start gap-4 p-5 rounded-xl border border-brand-200/30 bg-brand-200/5 relative overflow-hidden shadow-[0_0_30px_rgba(0,210,255,0.05)]">
                <div className="absolute inset-0 bg-gradient-to-r from-brand-200/10 via-brand-200/0 to-transparent pointer-events-none" />
                <div className="w-10 h-10 rounded-full bg-brand-200/20 flex items-center justify-center border border-brand-200/40 shadow-[0_0_15px_rgba(0,210,255,0.3)] flex-shrink-0 relative z-10 mt-0.5">
                  <Zap size={18} className="text-brand-200 animate-pulse" />
                </div>
                <div className="text-sm text-slate-300 leading-relaxed font-mono relative z-10">
                  <strong className="text-brand-200 font-bold tracking-widest uppercase block mb-1 drop-shadow-[0_0_5px_rgba(0,210,255,0.5)]">AI Code Synthesis</strong>
                  NEXTEST Neural Engine analyzed local implementation patterns, DOM structures, and architectural conventions. Executing generation sequence for missing validation blocks to seamlessly extend current matrix.
                </div>
              </div>

              {analysis.continuationCode?.map((c, i) => (
                <div key={i} className="card overflow-hidden border-white/10 group hover:border-brand-300/30 transition-colors duration-500">
                  <div className="flex items-center gap-3 px-6 py-4 border-b border-white/5 bg-surface-800/80">
                    <FileCode size={14} className="text-brand-300 group-hover:animate-pulse" />
                    <span className="font-mono text-sm text-white font-bold">{c.filePath}</span>
                    <span className="ml-auto tag bg-brand-300/10 border-brand-300/30 text-brand-300 text-[10px] tracking-widest uppercase shadow-[0_0_10px_rgba(58,134,255,0.2)]">Neural Generated</span>
                  </div>
                  <div className="p-5 bg-surface-900 text-xs text-brand-400 font-mono italic border-b border-white/5 opacity-80">
                    // {c.reasoning}
                  </div>
                  <div className="p-6 overflow-x-auto bg-surface-900/50">
                    <pre className="font-mono text-xs text-slate-300 leading-relaxed">
                      <code className="language-typescript">
                        {c.code}
                      </code>
                    </pre>
                  </div>
                  <div className="px-6 py-4 border-t border-white/5 flex gap-4 bg-surface-800/50">
                    <button className="btn-primary flex items-center gap-2"><ArrowRight size={14} className="rotate-90" /> IMPLEMENT MODULE</button>
                    <button className="btn-ghost flex items-center gap-2 font-mono text-[10px]">COPY SOURCE</button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
