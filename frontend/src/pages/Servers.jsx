import { useState } from 'react'
import { ChevronDown, ChevronRight, Plug } from 'lucide-react'
import { useApp, go } from '../store'
import { pretty } from '../ui'

const params = (schema) => {
  const props = schema?.properties || {}, req = new Set(schema?.required || [])
  return Object.entries(props).map(([k, v]) => ({ k, type: v.type || 'any', req: req.has(k) }))
}

export default function Servers() {
  const { snap } = useApp()
  const [open, setOpen] = useState(null)
  if (!snap.tools.length) {
    return (
      <div className="page">
        <div className="page-head"><h1>MCP servers</h1><p>The server under test and the tools it exposes.</p></div>
        <div className="empty"><Plug size={26} /><h3>No server connected</h3>
          <p>Go to the workspace and send a server URL, command or file.</p>
          <button className="btn primary" onClick={() => go('#/workspace')}>Open workspace</button></div>
      </div>
    )
  }
  return (
    <div className="page">
      <div className="page-head"><h1>MCP servers</h1><p>Discovered by connecting over MCP and listing tools. Nothing is called until you run an evaluation.</p></div>
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="eyebrow">Target server</div>
        <div className="target-name">{snap.target}</div>
        <span className="pill pass">Connected</span> <span className="muted">&nbsp;{snap.tools.length} tools · read-only policy on</span>
      </div>
      <div className="card tbl-wrap" style={{ padding: 0 }}>
        <table className="tbl">
          <thead><tr><th style={{ width: 28 }} /><th>Tool</th><th>Description</th><th>Inputs</th><th>Policy</th></tr></thead>
          <tbody>
            {snap.tools.map((t) => {
              const isOpen = open === t.name
              return [
                <tr key={t.name} className="click" onClick={() => setOpen(isOpen ? null : t.name)}>
                  <td>{isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}</td>
                  <td><code>{t.name}</code></td>
                  <td className={t.description.trim().length < 20 ? 'bad' : 'muted'}>{t.description || '—'}</td>
                  <td>{params(t.input_schema).map((p) => <span key={p.k} className="tooltag">{p.k}{p.req ? '*' : ''}: {p.type}</span>)}</td>
                  <td>{t.blocked ? <span className="pill warn">Blocked</span> : <span className="pill mute">Allowed</span>}</td>
                </tr>,
                isOpen && <tr key={t.name + '-s'}><td /><td colSpan={4}><pre className="code">{pretty(t.input_schema)}</pre></td></tr>,
              ]
            })}
          </tbody>
        </table>
      </div>
      <p className="hint">* required. Tools whose names look like write actions (delete, send, pay…) are blocked and never called.</p>
    </div>
  )
}
