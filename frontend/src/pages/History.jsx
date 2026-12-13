import { useEffect, useState } from 'react'
import { History as HistoryIcon, GitCompare } from 'lucide-react'
import { api } from '../api'
import { useApp, go } from '../store'
import { Flag, Spinner, fmtDate } from '../ui'

const sign = (n) => (n > 0 ? `+${n}` : String(n))
const tone = (n) => (n > 0 ? 'ok' : n < 0 ? 'bad' : 'muted')

function Compare({ a, b }) {
  // a = older, b = newer
  const A = a.results, B = b.results
  const cats = Object.keys(B.categories)
  const byName = (R) => Object.fromEntries(R.tests.map((t) => [t.name, t]))
  const ta = byName(A), tb = byName(B)
  const changed = Object.keys(tb).filter((n) => ta[n] && ta[n].passed !== tb[n].passed)
  const delta = Math.round((B.overall_score - A.overall_score) * 10) / 10
  return (
    <div className="card" style={{ marginBottom: 18 }}>
      <h3>Comparison · {a.id} → {b.id}</h3>
      <div className="grid g3" style={{ marginBottom: 14 }}>
        <div className="stat"><div className="k">{a.id}</div><div className="v">{A.overall_score}</div><div className="s"><Flag flag={A.flag} /></div></div>
        <div className="stat"><div className="k">Change</div><div className={`v ${tone(delta)}`}>{sign(delta)}</div><div className="s">points</div></div>
        <div className="stat"><div className="k">{b.id}</div><div className="v">{B.overall_score}</div><div className="s"><Flag flag={B.flag} /></div></div>
      </div>
      <table className="tbl">
        <thead><tr><th>Category</th><th className="r">{a.id}</th><th className="r">{b.id}</th><th className="r">Change</th></tr></thead>
        <tbody>{cats.map((c) => {
          const pa = A.categories[c]?.performance, pb = B.categories[c]?.performance
          const d = pa == null || pb == null ? null : Math.round((pb - pa) * 100)
          return <tr key={c}><td style={{ textTransform: 'capitalize' }}>{c}</td>
            <td className="r mono">{pa == null ? '—' : Math.round(pa * 100) + '%'}</td><td className="r mono">{pb == null ? '—' : Math.round(pb * 100) + '%'}</td>
            <td className={`r mono ${d == null ? 'muted' : tone(d)}`}>{d == null ? '—' : sign(d) + ' pts'}</td></tr>
        })}</tbody>
      </table>
      <div className="note-sep">
        <div className="eyebrow">Tests whose result changed</div>
        {changed.length === 0 ? <p className="muted" style={{ margin: '6px 0 0' }}>No test changed result between these runs.</p>
          : <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>{changed.map((n) => <li key={n}>{n}: <span className={tb[n].passed ? 'ok' : 'bad'}>{ta[n].passed ? 'PASS → FAIL' : 'FAIL → PASS'}</span></li>)}</ul>}
      </div>
    </div>
  )
}

export default function History() {
  const { runs, refreshRuns } = useApp()
  const [sel, setSel] = useState([])
  const [pair, setPair] = useState(null)
  useEffect(() => { refreshRuns() }, [refreshRuns])
  useEffect(() => {
    if (sel.length !== 2) { setPair(null); return }
    let dead = false
    const [x, y] = [...sel].sort() // EV ids sort chronologically
    Promise.all([api.runDetail(x), api.runDetail(y)]).then((p) => !dead && setPair(p)).catch(() => !dead && setPair(null))
    return () => { dead = true }
  }, [sel])
  const toggle = (id) => setSel((s) => s.includes(id) ? s.filter((x) => x !== id) : s.length >= 2 ? [s[1], id] : [...s, id])

  if (!runs.length) {
    return (
      <div className="page">
        <div className="page-head"><h1>History</h1><p>Every evaluation you run is saved here.</p></div>
        <div className="empty"><HistoryIcon size={26} /><h3>No runs yet</h3><p>Run an evaluation and it will appear here, ready to compare.</p>
          <button className="btn primary" onClick={() => go('#/workspace')}>Open workspace</button></div>
      </div>
    )
  }
  return (
    <div className="page">
      <div className="page-head"><h1>History</h1><p>Select two runs to compare them (for example before and after you fixed your server).</p></div>
      {pair ? <Compare a={pair[0]} b={pair[1]} /> : sel.length === 1 && <div className="hint" style={{ marginBottom: 12 }}><GitCompare size={14} style={{ verticalAlign: -2 }} /> Pick one more run to compare.</div>}
      <div className="card tbl-wrap" style={{ padding: 0 }}>
        <table className="tbl">
          <thead><tr><th style={{ width: 36 }} /><th>Run</th><th>Server</th><th>Date</th><th className="r">Score</th><th className="r">Tests</th><th className="r">Result</th></tr></thead>
          <tbody>{runs.map((r) => (
            <tr key={r.id} className="click" onClick={() => go(`#/evaluations/${r.id}`)}>
              <td onClick={(e) => e.stopPropagation()}><input type="checkbox" checked={sel.includes(r.id)} onChange={() => toggle(r.id)} aria-label={`Select ${r.id}`} /></td>
              <td className="id">{r.id}</td>
              <td style={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.target}</td>
              <td className="muted">{fmtDate(r.created_at)}</td>
              <td className="r mono">{r.score}</td>
              <td className="r mono muted">{r.summary?.tests_passed}/{r.summary?.tests_total}</td>
              <td className="r"><Flag flag={r.flag} /></td>
            </tr>))}</tbody>
        </table>
      </div>
    </div>
  )
}
