import { useEffect, useMemo, useState } from 'react'
import { FlaskConical, Play, Trash2 } from 'lucide-react'
import { useApp, go } from '../store'
import { BaselineBar, OriginBadge, Spinner, tc } from '../ui'

const CATS = ['accuracy', 'reliability', 'functionality', 'efficiency', 'consistency']
const ruleText = (e) => Object.entries(e).map(([k, v]) => (v === true ? k : `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)).join(' · ')

export default function Suites() {
  const { snap, busy, runWith } = useApp()
  const cfg = snap.config
  const key = JSON.stringify(cfg)
  const [d, setD] = useState(null)
  const [raw, setRaw] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { setD(cfg ? structuredClone(cfg) : null); setRaw(null); setErr('') }, [key])  // eslint-disable-line

  const wsum = useMemo(() => d ? CATS.reduce((a, c) => a + (Number(d.weights[c]) || 0), 0) || 1 : 1, [d])
  if (!d) {
    return (
      <div className="page">
        <div className="page-head"><h1>Test suites</h1><p>Weights, baseline and test cases.</p></div>
        <div className="empty"><FlaskConical size={26} /><h3>No test suite yet</h3>
          <p>Connect a server and answer the agent's questions. It will write the suite for you.</p>
          <button className="btn primary" onClick={() => go('#/workspace')}>Open workspace</button></div>
      </div>
    )
  }
  const setW = (c, v) => setD({ ...d, weights: { ...d.weights, [c]: v } })
  const setT = (k, v) => setD({ ...d, thresholds: { ...d.thresholds, [k]: v } })
  const toggleM = (n) => setD({ ...d, mandatory_tools: d.mandatory_tools.includes(n) ? d.mandatory_tools.filter((x) => x !== n) : [...d.mandatory_tools, n] })
  const delCase = (id) => setD({ ...d, test_cases: d.test_cases.filter((c) => c.id !== id) })
  const applyRaw = () => {
    try { const v = JSON.parse(raw); if (!Array.isArray(v)) throw new Error('must be a JSON array'); setD({ ...d, test_cases: v }); setRaw(null); setErr('') }
    catch (e) { setErr('Test cases JSON is invalid: ' + e.message) }
  }
  const run = async () => {
    const num = (x) => Number(x)
    const payload = {
      weights: Object.fromEntries(CATS.map((c) => [c, num(d.weights[c]) || 0])),
      thresholds: Object.fromEntries(Object.entries(d.thresholds).map(([k, v]) => [k, num(v)])),
      mandatory_tools: d.mandatory_tools, test_cases: d.test_cases,
    }
    if (await runWith(payload)) go('#/evaluations')
  }
  const th = d.thresholds
  const preview = { minimum: Number(th.pass_score), fail_below: Math.min(Number(th.warn_score), Number(th.pass_score)) }
  const bl = d.baseline

  return (
    <div className="page">
      <div className="page-head" style={{ display: 'flex', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
        <div><h1>Test suites</h1><p>{snap.target} · {d.test_cases.length} test cases. Edit anything, then run.</p></div>
        <div><button className="btn primary" disabled={!!busy || !d.test_cases.length} onClick={run}>{busy === 'run' ? <Spinner /> : <Play size={16} />} Run evaluation</button></div>
      </div>

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Baseline score</h3>
        <div className="field-grid" style={{ marginBottom: 10 }}>
          <div><label className="f">Minimum score to PASS</label><input type="number" min="0" max="100" value={th.pass_score} onChange={(e) => setT('pass_score', e.target.value)} /></div>
          <div><label className="f">FAIL below</label><input type="number" min="0" max="100" value={th.warn_score} onChange={(e) => setT('warn_score', e.target.value)} /></div>
        </div>
        <BaselineBar baseline={preview} />
        <div className="hint">Between the two numbers is a WARNING. {bl ? (bl.mode === 'user' ? 'Set by you. ' : 'Decided by the agent: ') + (bl.mode === 'user' ? '' : bl.rationale) : ''}</div>
      </div>

      <div className="grid g2" style={{ marginBottom: 16, alignItems: 'start' }}>
        <div className="card">
          <h3>Scoring weights</h3>
          {CATS.map((c) => (
            <div key={c} style={{ display: 'grid', gridTemplateColumns: '1fr 80px 52px', gap: 10, alignItems: 'center', marginBottom: 8 }}>
              <span style={{ textTransform: 'capitalize' }}>{c}</span>
              <input type="number" min="0" value={d.weights[c]} onChange={(e) => setW(c, e.target.value)} />
              <span className="muted mono" style={{ textAlign: 'right' }}>{Math.round(((Number(d.weights[c]) || 0) * 100) / wsum)}%</span>
            </div>
          ))}
          <div className="hint">Relative importance. They are normalised to 100.</div>
        </div>
        <div className="card">
          <h3>Thresholds</h3>
          <div className="field-grid">
            <div><label className="f">Max response (ms)</label><input type="number" min="10" value={th.max_response_ms} onChange={(e) => setT('max_response_ms', e.target.value)} /></div>
            <div><label className="f">Category target (0–1)</label><input type="number" min="0" max="1" step="0.05" value={th.category_pass} onChange={(e) => setT('category_pass', e.target.value)} /></div>
            <div><label className="f">Call timeout (s)</label><input type="number" min="1" max="120" value={th.call_timeout_s} onChange={(e) => setT('call_timeout_s', e.target.value)} /></div>
          </div>
          <h3 style={{ marginTop: 18 }}>Mandatory tools</h3>
          <div>{snap.tools.map((t) => (
            <span key={t.name} className={`check-pill ${d.mandatory_tools.includes(t.name) ? 'on' : ''}`} onClick={() => toggleM(t.name)}>{t.name}</span>
          ))}</div>
          <div className="hint">The evaluation FAILS if a mandatory tool is missing.</div>
        </div>
      </div>

      <div className="card tbl-wrap" style={{ padding: 0 }}>
        <div style={{ padding: '16px 20px 6px' }}><h3 style={{ margin: 0 }}>Test cases</h3></div>
        <table className="tbl">
          <thead><tr><th>ID</th><th>Test</th><th>Tool</th><th>Category</th><th>Source</th><th>Rule</th><th /></tr></thead>
          <tbody>
            {d.test_cases.map((c, i) => (
              <tr key={c.id}>
                <td className="id">{tc(i)}</td>
                <td>{c.name}{c.purpose && <div className="hint" style={{ marginTop: 0 }}>{c.purpose}</div>}</td>
                <td><code>{c.tool}</code></td>
                <td className="muted">{c.category}</td>
                <td><OriginBadge origin={c.origin || (c.auto ? 'auto' : 'user')} /></td>
                <td className="mono muted" style={{ fontSize: 12 }}>{ruleText(c.expect)}</td>
                <td className="r"><button className="icon-btn" title="Remove" onClick={() => delCase(c.id)}><Trash2 size={15} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ padding: '12px 20px 18px' }}>
          <div className="hint" style={{ marginBottom: 8 }}>Agent-written tests check behaviour (answers, rejects bad input), never invented values. To add an exact expectation, tell the agent in chat, e.g. <code>get_repo with name demo should return 42 stars</code>.</div>
          {raw == null
            ? <button className="btn sm" onClick={() => setRaw(JSON.stringify(d.test_cases, null, 2))}>Edit as JSON</button>
            : <><textarea value={raw} spellCheck={false} onChange={(e) => setRaw(e.target.value)} style={{ minHeight: 220 }} />
              <div style={{ marginTop: 8, display: 'flex', gap: 8, alignItems: 'center' }}>
                <button className="btn sm primary" onClick={applyRaw}>Apply JSON</button><button className="btn sm" onClick={() => { setRaw(null); setErr('') }}>Cancel</button>
                <span className="err">{err}</span></div></>}
        </div>
      </div>
    </div>
  )
}
