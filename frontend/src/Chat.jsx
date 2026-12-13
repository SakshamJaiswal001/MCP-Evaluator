import { useEffect, useRef, useState } from 'react'
import { Paperclip, Send, X, ArrowUpRight } from 'lucide-react'
import { useApp, go } from './store'
import { Md, Flag, Spinner, flagClass } from './ui'

const ACCEPT = '.py,.js,.mjs,.cjs'

function Card({ m }) {
  if (m.kind === 'run') {
    return (
      <div className="runcard">
        <div className={`big v ${flagClass(m.flag)}`}>{m.score}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div><Flag flag={m.flag} /> <span className="muted">{m.summary.tests_passed}/{m.summary.tests_total} tests passed</span></div>
          <div className="muted mono" style={{ fontSize: 12, marginTop: 3 }}>{m.run_id}</div>
        </div>
        <button className="btn sm" onClick={() => go(`#/evaluations/${m.run_id}`)}>Open report <ArrowUpRight size={14} /></button>
      </div>
    )
  }
  return <div className="runcard"><button className="btn sm" onClick={() => go(m.to)}>Open report <ArrowUpRight size={14} /></button></div>
}

export default function Chat() {
  const { messages, chips, busy, send, sid, events } = useApp()
  const [text, setText] = useState('')
  const [file, setFile] = useState(null)
  const [drag, setDrag] = useState(false)
  const log = useRef(null)
  const fileIn = useRef(null)

  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' }) }, [messages, busy, events.length])

  const submit = async (e) => {
    e?.preventDefault()
    const t = text.trim()
    if ((!t && !file) || busy) return
    setText(''); const f = file; setFile(null)
    await send(t, f)
  }
  const pick = (f) => { if (f) setFile(f) }
  const label = busy === 'upload' ? 'Uploading' : busy === 'run' ? 'Running tests' : 'Thinking'
  const done = events.filter((e) => e.type === 'case_done').length
  const total = events.find((e) => e.type === 'start')?.total

  return (
    <div className={`card chat ${drag ? 'drop-on' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files?.[0]) }}>
      <div className="chat-log" ref={log}>
        {messages.map((m) => m.role === 'card'
          ? <Card key={m.id} m={m} />
          : <div key={m.id} className={`msg ${m.role === 'user' ? 'user' : ''}`}><div className="bub"><Md text={m.text} /></div></div>)}
        {busy && (
          <div className="msg"><div className="bub">
            <span className="dots"><span /><span /><span /></span> {label}
            {busy !== 'upload' && total ? <span className="muted"> · {done}/{total} tests</span> : null}
          </div></div>
        )}
      </div>
      {!busy && chips.length > 0 && (
        <div className="chips">{chips.map((c) => <button key={c} className="chip" onClick={() => send(c)}>{c}</button>)}</div>
      )}
      <form className="composer" onSubmit={submit}>
        {file && <div className="attach-chip">{file.name}<button type="button" className="icon-btn" aria-label="Remove file" onClick={() => setFile(null)}><X size={14} /></button></div>}
        <div className="composer-row">
          <button type="button" className="icon-btn" title="Attach an MCP server file (.py or .js)" onClick={() => fileIn.current?.click()}><Paperclip size={18} /></button>
          <input ref={fileIn} type="file" accept={ACCEPT} hidden onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
          <input type="text" value={text} autoFocus disabled={!sid} autoComplete="off"
            placeholder="Paste an MCP server URL or command, drop a .py / .js file, or answer the agent…"
            onChange={(e) => setText(e.target.value)} />
          <button className="btn primary" disabled={!!busy || (!text.trim() && !file)}>{busy ? <Spinner /> : <Send size={16} />}</button>
        </div>
      </form>
    </div>
  )
}
