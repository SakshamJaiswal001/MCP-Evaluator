import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

let uid = 0
const mk = (role, text, extra = {}) => ({ id: ++uid, role, text, ...extra })

export function AppProvider({ children }) {
  const [sid, setSid] = useState(null)
  const [llm, setLlm] = useState(false)
  const [messages, setMessages] = useState([])
  const [chips, setChips] = useState([])
  const [snap, setSnap] = useState({ stage: 'connect', tools: [], config: null, results: null, running: false })
  const [busy, setBusy] = useState(null) // 'message' | 'upload' | 'run' | null
  const [events, setEvents] = useState([])
  const [runs, setRuns] = useState([])
  const [fatal, setFatal] = useState(null)
  const since = useRef(0)

  const refreshRuns = useCallback(async () => {
    try { setRuns((await api.runs()).runs || []) } catch { /* history is optional */ }
  }, [])

  // ---- boot: start a session, load history
  useEffect(() => {
    let dead = false
    ;(async () => {
      try {
        const s = await api.start()
        if (dead) return
        setSid(s.sid); setLlm(s.llm); setChips(s.chips || [])
        setMessages([mk('assistant', s.message)])
        refreshRuns()
      } catch (e) {
        setFatal('Cannot reach the evaluator API. Is `python app.py` running?')
      }
    })()
    return () => { dead = true }
  }, [refreshRuns])

  // ---- live progress while a request is in flight
  useEffect(() => {
    if (!busy || !sid) return
    since.current = 0
    setEvents([])
    const t = setInterval(async () => {
      try {
        const p = await api.progress(sid, since.current)
        if (p.reset) setEvents(p.events)
        else if (p.events.length) setEvents((e) => [...e, ...p.events])
        since.current = p.next
      } catch { /* transient */ }
    }, 350)
    return () => clearInterval(t)
  }, [busy, sid])

  const apply = useCallback((out) => {
    const add = (out.messages || []).map((m) => mk(m.role || 'assistant', m.text))
    const state = out.state
    if (state) setSnap(state)
    if (out.ui?.type === 'results' && state?.results) {
      const r = state.results
      add.push(mk('card', '', { kind: 'run', run_id: r.run_id, score: r.overall_score, flag: r.flag, summary: r.summary }))
    }
    if (out.ui?.type === 'report_link') add.push(mk('card', '', { kind: 'link', to: '#/evaluations' }))
    setMessages((m) => [...m, ...add])
    setChips(out.chips || [])
    if (out.ui?.type === 'results') refreshRuns()
  }, [refreshRuns])

  const send = useCallback(async (text, file) => {
    if (!sid || busy) return
    const shown = [text, file ? `Attached: ${file.name}` : ''].filter(Boolean).join('\n')
    setMessages((m) => [...m, mk('user', shown)])
    setChips([])
    try {
      let token = null
      if (file) {
        setBusy('upload')
        const up = await api.upload(sid, file)
        token = up.token
      }
      setBusy('message')
      apply(await api.message(sid, text, token))
    } catch (e) {
      setMessages((m) => [...m, mk('assistant', `Request failed: ${e.message}`)])
    } finally { setBusy(null) }
  }, [sid, busy, apply])

  const runWith = useCallback(async (config) => {
    if (!sid || busy) return false
    setBusy('run')
    try {
      const out = await api.run(sid, config)
      apply(out)
      return true
    } catch (e) {
      setMessages((m) => [...m, mk('assistant', `Run failed: ${e.message}`)])
      return false
    } finally { setBusy(null) }
  }, [sid, busy, apply])

  const value = useMemo(() => ({
    sid, llm, messages, chips, snap, busy, events, runs, fatal, send, runWith, refreshRuns,
  }), [sid, llm, messages, chips, snap, busy, events, runs, fatal, send, runWith, refreshRuns])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

// ---- tiny hash router: #/workspace, #/evaluations/EV-003 ...
export function useRoute() {
  const read = () => {
    const parts = (location.hash.replace(/^#\/?/, '') || 'workspace').split('/')
    return { page: parts[0] || 'workspace', id: parts[1] || null }
  }
  const [route, setRoute] = useState(read)
  useEffect(() => {
    const h = () => setRoute(read())
    addEventListener('hashchange', h)
    return () => removeEventListener('hashchange', h)
  }, [])
  return route
}
export const go = (path) => { location.hash = path }
