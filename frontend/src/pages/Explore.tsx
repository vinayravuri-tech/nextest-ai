import { useState } from 'react'
import { Globe, Search, AlertCircle, Zap, KeyRound, Lock, Code2, FileCode2, FolderUp } from 'lucide-react'
import { exploreApi } from '../utils/api'

type FrameworkOption = {
  value: string
  label: string
}

const FRAMEWORKS: FrameworkOption[] = [
  { value: 'playwright', valueLabel: 'Playwright (TypeScript)' } as any,
] as any

const FRAMEWORKS_FIXED: FrameworkOption[] = [
  { value: 'playwright', label: 'Playwright (TypeScript)' },
  { value: 'python-playwright', label: 'Playwright (Python)' },
  { value: 'python-selenium', label: 'Selenium (Python)' },
  { value: 'java-selenium', label: 'Selenium (Java)' },
  { value: 'java-playwright', label: 'Playwright (Java)' },
]

export default function Explore() {
  const [url, setUrl] = useState('')
  const [loginUrl, setLoginUrl] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [framework, setFramework] = useState<string>('java-selenium')
  const [requirement, setRequirement] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [scripts, setScripts] = useState<Record<string, string>>({})
  const [selectedFile, setSelectedFile] = useState<string | null>(null)
  const [repoFiles, setRepoFiles] = useState<FileList | null>(null)

  const handleGenerate = async () => {
    setError(null)
    setScripts({})
    setSelectedFile(null)

    if (!url) {
      setError('Please enter a URL to explore.')
      return
    }
    if (!framework) {
      setError('Please select a framework.')
      return
    }

    setLoading(true)
    try {
      let data: any

      // If repo files provided, use multipart endpoint so backend can extract patterns
      if (repoFiles && repoFiles.length > 0) {
        const fd = new FormData()
        fd.append('url', url)
        fd.append('framework', framework)
        if (requirement) fd.append('requirement', requirement)

        if (username && password) {
          fd.append('auth', JSON.stringify({
            loginUrl: loginUrl || url,
            username,
            password,
          }))
        }

        Array.from(repoFiles).forEach(f => fd.append('files', f))
        const resp = await exploreApi.generateScriptsWithFiles(fd)
        data = resp.data
      } else {
        const payload: any = { url, framework, requirement }
        if (username && password) {
          payload.auth = { loginUrl: loginUrl || url, username, password }
        }
        const resp = await exploreApi.generateScripts(payload)
        data = resp.data
      }

      if (data?.success && data?.scripts) {
        setScripts(data.scripts)
        const firstFile = Object.keys(data.scripts)[0] || null
        setSelectedFile(firstFile)
      } else {
        setError('No scripts were returned from the AI engine.')
      }
    } catch (err: any) {
      setError(err?.response?.data?.error || err.message || 'Failed to explore and generate scripts.')
    } finally {
      setLoading(false)
    }
  }

  const currentContent = selectedFile ? scripts[selectedFile] : ''

  return (
    <div className="space-y-6 animate-fade-up max-w-5xl">
      <div>
        <div className="flex items-center gap-3 mb-1">
          <div className="w-1 h-6 rounded-full" style={{ background: 'linear-gradient(180deg, #00d2ff, #3a86ff)' }} />
          <h1 className="font-display text-2xl tracking-[0.1em] text-white">EXPLORE & GENERATE</h1>
        </div>
        <p className="text-[11px] text-slate-500 font-mono tracking-[0.2em] uppercase ml-4">
          Login · Explore · Generate scripts only (no pipeline)
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1.2fr)] gap-6">
        <div className="card p-6 space-y-5">
          <div className="flex items-start gap-3 p-3 rounded-xl border border-brand-500/20 bg-brand-500/5">
            <AlertCircle size={18} className="text-brand-300 flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-xs text-slate-200 font-semibold">Exclusive script generation mode</p>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Provide a URL, optional login credentials, and your test requirement/steps.
                NEXTEST will log in (if needed), explore the live UI, and return a complete test project
                for the selected framework — without running the full pipeline.
              </p>
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-md border border-red-500/40 bg-red-500/10 text-[11px] text-red-100">
              {error}
            </div>
          )}

          <div className="space-y-3">
            <label className="label text-brand-200">Target URL</label>
            <div className="flex gap-2">
              <div className="flex-1 relative">
                <Globe size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input
                  className="input pl-9 w-full"
                  type="url"
                  placeholder="https://your-app/target-page"
                  value={url}
                  onChange={e => setUrl(e.target.value)}
                />
              </div>
            </div>
          </div>

          <div className="space-y-3">
            <label className="label text-slate-200 flex items-center gap-2">
              <KeyRound size={14} /> Optional login (URL + credentials)
            </label>
            <input
              className="input w-full text-xs mb-2"
              type="url"
              placeholder="Login URL (defaults to target URL)"
              value={loginUrl}
              onChange={e => setLoginUrl(e.target.value)}
            />
            <div className="flex gap-2">
              <div className="flex-1">
                <input
                  className="input w-full text-xs"
                  type="text"
                  placeholder="Username"
                  value={username}
                  onChange={e => setUsername(e.target.value)}
                />
              </div>
              <div className="flex-1 relative">
                <Lock size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input
                  className="input pl-8 w-full text-xs"
                  type="password"
                  placeholder="Password"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                />
              </div>
            </div>
            <p className="text-[10px] text-slate-500">
              Credentials are used only at runtime to log in and explore the app; they are not stored in the model.
            </p>
          </div>

          <div className="space-y-3">
            <label className="label text-slate-200 flex items-center gap-2">
              <Code2 size={14} /> Framework
            </label>
            <select
              className="input w-full text-xs"
              value={framework}
              onChange={e => setFramework(e.target.value)}
            >
              {FRAMEWORKS_FIXED.map(f => (
                <option key={f.value} value={f.value}>
                  {f.label}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-2">
            <label className="label text-slate-200 flex items-center gap-2">
              <FileCode2 size={14} /> Requirement / Steps
            </label>
            <textarea
              className="input w-full h-32 text-xs font-mono"
              placeholder="Describe your scenario and steps here (e.g. Base Rent Adjustment History flow)..."
              value={requirement}
              onChange={e => setRequirement(e.target.value)}
            />
            <p className="text-[10px] text-slate-500">
              You can paste plain English test case steps; the AI will translate them into framework-specific test code using the live UI context.
            </p>
          </div>

          <div className="space-y-2">
            <label className="label text-slate-200 flex items-center gap-2">
              <FolderUp size={14} /> Repo context (optional)
            </label>
            <input
              className="input w-full text-xs"
              type="file"
              multiple
              // @ts-expect-error - supported by Chromium browsers for folder selection
              webkitdirectory=""
              onChange={(e) => setRepoFiles(e.target.files)}
            />
            <p className="text-[10px] text-slate-500">
              Upload your existing test framework files (or select a folder). The generator will match your project’s
              structure, naming, helpers, and page objects.
            </p>
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              className="btn-primary flex items-center gap-2 px-6"
              onClick={handleGenerate}
              disabled={loading}
            >
              {loading ? (
                <>
                  <Zap size={14} className="animate-pulse" /> Generating...
                </>
              ) : (
                <>
                  <Search size={14} /> Explore & Generate
                </>
              )}
            </button>
          </div>
        </div>

        <div className="card p-6 space-y-3 min-h-[320px]">
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-semibold text-slate-200 flex items-center gap-2">
              <FileCode2 size={14} /> Generated scripts
            </p>
            <p className="text-[10px] text-slate-500">
              {Object.keys(scripts).length ? `${Object.keys(scripts).length} files` : 'No scripts yet'}
            </p>
          </div>

          {Object.keys(scripts).length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-center text-[11px] text-slate-500">
              <p>No scripts generated yet.</p>
              <p className="mt-1">Fill the form on the left and click “Explore & Generate”.</p>
            </div>
          ) : (
            <div className="grid grid-cols-[minmax(0,0.8fr)_minmax(0,1.4fr)] gap-3 h-[340px]">
              <div className="border border-white/5 rounded-lg bg-black/20 overflow-auto text-[11px]">
                {Object.keys(scripts).map(file => (
                  <button
                    key={file}
                    type="button"
                    onClick={() => setSelectedFile(file)}
                    className={`w-full text-left px-3 py-2 border-b border-white/5 hover:bg-white/5 ${
                      selectedFile === file ? 'bg-brand-500/20 text-brand-100' : 'text-slate-200'
                    }`}
                  >
                    {file}
                  </button>
                ))}
              </div>
              <div className="border border-white/5 rounded-lg bg-black/40 overflow-auto text-[11px] font-mono p-3">
                {currentContent ? (
                  <pre className="whitespace-pre text-slate-100">{currentContent}</pre>
                ) : (
                  <p className="text-slate-500">Select a file to view its contents.</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
