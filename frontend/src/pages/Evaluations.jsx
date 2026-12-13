import { useEffect, useMemo, useState } from 'react'
import { BarChart3, Check, Circle, Download, Minus, X } from 'lucide-react'
import { api } from '../api'
import { useApp, useRoute, go } from '../store'
import { BaselineBar, Flag, OriginBadge, Spinner, Stat, fmtDate, fmtMs, plural, pretty, tc } from '../ui'

/* ------------------------------------------------------------------ live execution */
export function LiveList({ events, cases, compact }) {
  const state = useMemo(() => {
    const m = {}
    for (const e of events) {
      if (e.type === 'case_start') m[e.id] = { status: 'running' }
      if (e.type === 'case_done') m[e.id] = { status: e.skipped ? 'skipped' : (e.exception ? 'crash' : 'done'), ms: e.ms, is_error: e.is_error, note: e.skipped || e.exception }
    }
    return m
  }, [events])
  const done = Object.values(state).filter((s) => s.status !== 'running').length
  const icon = (s) => !s ? <Circle size={14} className="q" /> : s.status === 'running' ? <Spinner size={14} />
    : s.status === 'crash' ? <X size={15} className="bad" /> : s.status === 'skipped' ? <Minus size={15} className="q" /> : <Check size={15} className="ok" />
  return (
    <div>
      <div className="bar-top"><span className="muted">{done} of {cases.length} executed</span></div>
      <div className="track" style={{ marginBottom: 8 }}><div className="fill live" style={{ width: `${cases.length ? (done / cases.length) * 100 : 0}%` }} /></div>
      <div style={{ maxHeight: compact ? 260 : 'none', overflowY: compact ? 'auto' : 'visible' }}>
        {cases.map((c, i) => {
          const s = state[c.id]
          return (
            <div key={c.id} className="live-row">
              {icon(s)}
              <div style={{ minWidth: 0 }}>
                <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: s ? 'var(--text)' : 'var(--faint)' }}>{c.name}</div>
                {!compact && <div className="id">{tc(i)} · {c.tool}</div>}
              </div>
              <div className="mono muted" style={{ fontSize: 12 }}>{s?.status === 'running' ? '…' : s?.note ? s.note.slice(0, 24) : s?.ms != null ? fmtMs(s.ms) : ''}</div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ inspector drawer */
function Inspector({ test, index, disc, onClose }) {
  useEffect(() => {
    const h = (e) => e.key === 'Escape' && onClose()
    addEventListener('keydown', h)
    return () => removeEventListener('keydown', h)
  }, [onClose])
  if (!test) return null
  const verdict = test.skipped ? 'SKIPPED' : test.passed ? 'PASS' : 'FAIL'
  const tone = test.skipped ? 'mute' : test.passed ? 'pass' : 'fail'
  return (
    <>
      <div className="drawer-bg" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Test inspector">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start' }}>
          <div><div className="id">{tc(index)} · {test.category}</div><h2>{test.name}</h2></div>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div style={{ margin: '10px 0 14px', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <span className={`pill ${tone}`}>{verdict}</span><OriginBadge origin={test.origin} /><span className="pill mute mono">{test.tool}</span>
          {test.avg_ms != null && <span className="pill mute">{fmtMs(test.avg_ms)}</span>}
        </div>
        <div className="eyebrow">Evaluator verdict</div>
        <p style={{ marginTop: 4 }}>{test.detail}</p>

        {(test.expected != null || test.actual != null) && (
          <div className="cmp">
            <div><span className="eyebrow">Expected</span><pre className="code">{pretty(test.expected) || '—'}</pre></div>
            <div><span className="eyebrow">Actual</span><pre className="code">{pretty(test.actual) || '—'}</pre></div>
          </div>
        )}
        <div className="note-sep"><div className="eyebrow">Input sent</div><pre className="code">{pretty(test.input)}</pre></div>
        <div className="note-sep"><div className="eyebrow">Rule checked</div><pre className="code">{pretty(test.rule)}</pre></div>
        {test.calls?.length > 0 && (
          <div className="note-sep"><div className="eyebrow">Raw execution ({test.calls.length} call{test.calls.length > 1 ? 's' : ''})</div>
            {test.calls.slice(0, 3).map((c, i) => (
              <pre key={i} className="code" style={{ marginTop: 6 }}>{`#${i + 1}  ${fmtMs(c.ms)}  ${c.exception ? 'CRASH ' + c.exception : c.is_error ? 'error' : 'ok'}\n${c.text}`}</pre>
            ))}</div>
        )}
        {test.origin === 'generated' && (
          <div className="note-sep hint">Written by the agent from the tool schema. It checks behaviour, not exact values, so treat a failure as a lead to inspect.</div>
        )}
        {disc?.suggestion && (
          <div className="note-sep"><div className="eyebrow">Suggested fix · not part of the score</div><p style={{ marginTop: 4 }}>{disc.suggestion}</p></div>
        )}
      </aside>
    </>
  )
}

/* ------------------------------------------------------------------ report */
function Report({ doc }) {
  const R = doc.results, S = R.summary
  const [filter, setFilter] = useState('all')
  const [open, setOpen] = useState(null)
  const tests = R.tests.map((t, i) => ({ ...t, _i: i }))
  const shown = tests.filter((t) => filter === 'all' || (filter === 'failed' && !t.passed && !t.skipped) || (filter === 'passed' && t.passed) || (filter === 'agent' && t.origin === 'generated'))
  const discOf = (t) => R.discrepancies.find((d) => d.test_id === t.id)
  const crit = R.discrepancies.filter((d) => d.severity === 'critical').length
  const scoreTone = R.flag === 'PASS' ? 'pass' : R.flag === 'WARNING' ? 'warn' : 'fail'
  const B = R.baseline

  return (
    <div className="page">
      <div className="rep-head">
        <div>
          <div className="eyebrow">Evaluation report</div>
          <h1 className="rep-title">{doc.target}</h1>
          <div className="rep-sub"><span className="mono">{doc.id}</span> · Completed {fmtDate(doc.created_at)}</div>
          <div style={{ marginTop: 10 }}><Flag flag={R.flag} /></div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <a className="btn sm" href={api.exportUrl(doc.id, 'json')}><Download size={14} /> JSON</a>
          <a className="btn sm" href={api.exportUrl(doc.id, 'html')}><Download size={14} /> HTML</a>
        </div>
      </div>

      <section className="sec">
        <h2><em>01 /</em> Overall performance</h2>
        <div className="grid g4">
          <Stat k="Overall score" v={R.overall_score} tone={scoreTone} s="Out of 100" />
          <Stat k="Tests passed" v={`${S.tests_passed}/${S.tests_total}`} s={`${S.tests_total ? Math.round((S.tests_passed / S.tests_total) * 100) : 0}% success rate`} />
          <Stat k="Average latency" v={fmtMs(S.avg_ms)} s="Per tool call" />
          <Stat k="Issues detected" v={String(R.discrepancies.length).padStart(2, '0')} tone={R.discrepancies.length ? 'warn' : ''} s={`${crit} critical · ${plural(R.discrepancies.length - crit, 'warning')}`} />
        </div>
        {B && (
          <div className="card" style={{ marginTop: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
              <div className="eyebrow">Against baseline</div>
              <div className={B.delta < 0 ? 'bad' : B.unmeasured?.length ? 'warn' : 'ok'} style={{ fontWeight: 600 }}>{B.delta >= 0 ? '+' : ''}{B.delta} vs minimum {B.minimum}</div>
            </div>
            <BaselineBar baseline={B} score={R.overall_score} />
            {B.unmeasured?.length > 0 && (
              <div className="notice" style={{ marginTop: 12 }}><b>Partial score.</b> It covers {B.coverage}% of your weighting. Not measured: {B.unmeasured.join(', ')}. Add exact expected answers to measure them, otherwise read this as an upper bound.</div>
            )}
            <div className="hint">{B.mode === 'user' ? 'Baseline set by you. ' : 'Baseline decided by the agent. '}{B.rationale}</div>
            <div className="hint">{R.flag_reasons.join(' · ')}</div>
          </div>
        )}
      </section>

      <section className="sec">
        <h2><em>02 /</em> Category performance</h2>
        <div className="card">
          {Object.entries(R.categories).map(([k, c]) => (
            <div className="bar-row" key={k}>
              <div className="bar-top"><span style={{ textTransform: 'capitalize' }}>{k}</span>
                <span className="pc">{c.performance == null ? 'not measured' : `${Math.round(c.performance * 100)}% · ${c.points}/${c.weight} pts`}</span></div>
              <div className="track"><div className="fill" style={{ width: `${(c.performance || 0) * 100}%` }} /></div>
              <div className="hint">{c.detail}{c.performance == null ? '. Its weight was redistributed to measured categories.' : ''}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="sec">
        <h2><em>03 /</em> Test execution results</h2>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 10 }}>
          <span className="muted">{S.tests_total} test cases executed · {S.tests_passed} passed · {S.tests_total - S.tests_passed} failed</span>
          <div className="seg">{[['all', 'All'], ['failed', 'Failed'], ['passed', 'Passed'], ['agent', 'Agent-written']].map(([k, l]) => (
            <button key={k} className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>{l}</button>))}</div>
        </div>
        <div className="card tbl-wrap" style={{ padding: 0 }}>
          <table className="tbl">
            <thead><tr><th>ID</th><th>Test</th><th>Tool</th><th>Source</th><th className="r">Latency</th><th className="r">Result</th></tr></thead>
            <tbody>
              {shown.map((t) => (
                <tr key={t.id} className="click" onClick={() => setOpen(t._i)}>
                  <td className="id">{tc(t._i)}</td>
                  <td>{t.name}<div className="hint" style={{ marginTop: 0 }}>{t.category}</div></td>
                  <td><code>{t.tool}</code></td>
                  <td><OriginBadge origin={t.origin} /></td>
                  <td className="r mono muted">{t.avg_ms == null ? '—' : fmtMs(t.avg_ms)}</td>
                  <td className="r"><span className={`pill ${t.skipped ? 'mute' : t.passed ? 'pass' : 'fail'}`}>{t.skipped ? 'SKIP' : t.passed ? 'PASS' : 'FAIL'}</span></td>
                </tr>
              ))}
              {!shown.length && <tr><td colSpan={6} className="muted" style={{ padding: 22, textAlign: 'center' }}>No tests match this filter.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <section className="sec">
        <h2><em>04 /</em> Detected discrepancies</h2>
        {R.discrepancies.length === 0 && <div className="card muted">None. Every check passed.</div>}
        {R.discrepancies.map((d, i) => {
          const idx = tests.findIndex((t) => t.id === d.test_id)
          return (
            <button key={i} className={`disc ${d.severity}`} onClick={() => idx >= 0 && setOpen(idx)} style={{ cursor: idx >= 0 ? 'pointer' : 'default' }}>
              <div className="disc-top"><b>{d.test}</b>
                <span style={{ display: 'flex', gap: 6 }}>{d.origin === 'generated' && <OriginBadge origin="generated" />}<span className={`pill ${d.severity === 'critical' ? 'fail' : 'warn'}`}>{d.severity === 'critical' ? 'Failed' : 'Warning'}</span></span></div>
              <div className="m">{d.message}</div>
              {d.expected != null && d.actual != null && <div className="m mono" style={{ fontSize: 12 }}>expected {String(pretty(d.expected)).slice(0, 70)} · got {String(pretty(d.actual)).slice(0, 70)}</div>}
            </button>
          )
        })}
      </section>

      <section className="sec">
        <h2><em>05 /</em> Evaluator summary</h2>
        <div className="card">
          <p style={{ margin: 0 }}>Scored {R.overall_score}/100 across {S.tests_total} tests: <b>{R.flag}</b>. {R.flag_reasons.join('; ')}.</p>
          <div className="hint">This summary is generated from deterministic checks. No model judged any output.</div>
          {R.discrepancies.some((d) => d.suggestion) && (
            <div className="note-sep">
              <div className="eyebrow">Suggested fixes · advisory, not part of the score</div>
              <ul style={{ margin: '8px 0 0', paddingLeft: 20 }}>
                {[...new Map(R.discrepancies.filter((d) => d.suggestion).map((d) => [d.test, d])).values()].slice(0, 6).map((d) => <li key={d.test}><b>{d.test}:</b> <span className="muted">{d.suggestion}</span></li>)}
              </ul>
            </div>
          )}
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 12 }} className="faint mono"><span>Evaluation ID: {doc.id}</span><span>MCP Evaluator v0.2</span></div>
      </section>

      {open != null && <Inspector test={tests[open]} index={open} disc={discOf(tests[open])} onClose={() => setOpen(null)} />}
    </div>
  )
}

/* ------------------------------------------------------------------ page */
export default function Evaluations() {
  const { id } = useRoute()
  const { snap, busy, events, runs } = useApp()
  const [doc, setDoc] = useState(null)
  const [err, setErr] = useState('')
  const targetId = id || snap.run_id || runs[0]?.id

  useEffect(() => {
    if (!targetId || busy === 'run') return
    let dead = false
    setErr('')
    api.runDetail(targetId).then((d) => !dead && setDoc(d)).catch((e) => !dead && (setDoc(null), setErr(e.message)))
    return () => { dead = true }
  }, [targetId, busy])

  if (busy === 'run') {
    return (
      <div className="page">
        <div className="page-head"><h1>Live execution</h1><p>Tests are running against <b>{snap.target}</b>. Results are scored afterwards, from the saved outputs.</p></div>
        <div className="card"><LiveList events={events} cases={snap.config?.test_cases || []} /></div>
      </div>
    )
  }
  if (!targetId) {
    return (
      <div className="page">
        <div className="page-head"><h1>Evaluations</h1><p>Reports appear here after a run.</p></div>
        <div className="empty"><BarChart3 size={26} /><h3>No evaluation yet</h3><p>Connect a server in the workspace and say <span className="kbd">run</span>.</p>
          <button className="btn primary" onClick={() => go('#/workspace')}>Open workspace</button></div>
      </div>
    )
  }
  if (err) return <div className="page"><div className="empty"><h3>{err}</h3></div></div>
  if (!doc) return <div className="page"><div className="muted"><Spinner /> Loading report…</div></div>
  return <Report doc={doc} />
}
