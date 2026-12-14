import { useEffect, useRef, useCallback } from 'react'
import { io, Socket } from 'socket.io-client'
import { useProjectStore } from '../store/projectStore'

const WS_URL = import.meta.env.VITE_WS_URL || window.location.origin

export function usePipelineSocket(projectId: string | null) {
  const socketRef = useRef<Socket | null>(null)
  const {
    addLog, setCurrentPhase, setIsRunning, updateProject,
    setActiveAgent, addScenarioCount, setAgentStatus,
  } = useProjectStore()

  const connect = useCallback(() => {
    if (!projectId) return

    socketRef.current = io(WS_URL, {
      auth: { projectId },
      transports: ['websocket'],
    })
    const socket = socketRef.current

    socket.on('connect', () => socket.emit('join:project', projectId))

    // ── Existing events (unchanged) ───────────────────────────────────────────
    socket.on('pipeline:log', (data: { phase: string; message: string; level: string; agent?: string; timestamp?: string }) => {
      addLog({ timestamp: data.timestamp || new Date().toISOString(), phase: data.phase, message: data.message, level: data.level as any })
    })

    socket.on('pipeline:phase', (data: { phase: number; name: string; agent?: string }) => {
      setCurrentPhase(data.phase)
      if (data.agent) setActiveAgent(data.agent)
    })

    socket.on('pipeline:started', () => setIsRunning(true))

    socket.on('pipeline:completed', (data: { projectId: string; summary: any }) => {
      setIsRunning(false)
      setActiveAgent(null)
      updateProject(data.projectId, { status: 'done' })
    })

    socket.on('pipeline:error', (data: { message: string }) => {
      setIsRunning(false)
      setActiveAgent(null)
      addLog({ timestamp: new Date().toISOString(), phase: 'error', message: `Pipeline error: ${data.message}`, level: 'error' })
    })

    socket.on('codebase:analysis:progress', (data: { percent: number; message: string }) => {
      addLog({ timestamp: new Date().toISOString(), phase: 'codebase', message: `[${data.percent}%] ${data.message}`, level: 'info' })
    })

    // ── New: PentAGI-inspired agent events ────────────────────────────────────
    // Which agent is currently active (explorer / analyst / generator / executor / orchestrator)
    socket.on('pipeline:agent', (data: { agent: string; status: string; phase: string }) => {
      setActiveAgent(data.agent)
      setAgentStatus(data.agent, data.status)
    })

    // Scenarios were generated — update count in UI
    socket.on('pipeline:scenarios', (data: { count: number; scenarios: any[] }) => {
      addScenarioCount(data.count)
      addLog({ timestamp: new Date().toISOString(), phase: 'generate', message: `🧠 ${data.count} scenarios generated`, level: 'success' })
    })

    // Script files were generated
    socket.on('pipeline:scripts', (data: { fileCount: number; files: string[] }) => {
      addLog({ timestamp: new Date().toISOString(), phase: 'script', message: `📝 ${data.fileCount} files written: ${data.files.slice(0,3).join(', ')}`, level: 'success' })
    })

    // Individual test result
    socket.on('pipeline:test', (data: { id: string; name: string; status: string; duration: number }) => {
      const icon = data.status === 'pass' ? '✅' : '❌'
      addLog({ timestamp: new Date().toISOString(), phase: 'execute', message: `${icon} ${data.id} — ${data.name} (${data.duration}ms)`, level: data.status === 'pass' ? 'success' : 'error' })
    })

    // Agent memory recalled at start
    socket.on('pipeline:memory', (data: { count: number; type: string }) => {
      addLog({ timestamp: new Date().toISOString(), phase: 'explore', message: `🧠 Recalled ${data.count} past ${data.type} from memory`, level: 'info' })
    })

    return () => socket.disconnect()
  }, [projectId, addLog, setCurrentPhase, setIsRunning, updateProject, setActiveAgent, addScenarioCount, setAgentStatus])

  useEffect(() => {
    const cleanup = connect()
    return () => { cleanup?.(); socketRef.current?.disconnect() }
  }, [connect])

  return socketRef.current
}
