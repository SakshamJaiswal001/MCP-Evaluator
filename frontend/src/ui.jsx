import { Fragment } from 'react'

export const flagClass = (f) => (f === 'PASS' ? 'pass' : f === 'WARNING' ? 'warn' : 'fail')
export const Flag = ({ flag }) => <span className={`pill ${flagClass(flag)}`}>{flag}</span>

export const fmtMs = (ms) => (ms == null ? 'n/a' : ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`)
export const fmtDate = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) + ' · ' +
    d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}
export const pretty = (v) => (v == null ? '' : typeof v === 'string' ? v : JSON.stringify(v, null, 2))
export const tc = (i) => `TC-${String(i + 1).padStart(3, '0')}`

export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

export const Stat = ({ k, v, s, tone }) => (
  <div className="stat"><div className="k">{k}</div><div className={`v ${tone || ''}`}>{v}</div>{s && <div className="s">{s}</div>}</div>
)

export function OriginBadge({ origin }) {
  if (origin === 'generated') return <span className="pill info" title="Written by the agent. Checks behaviour, never an invented value.">Agent</span>
  if (origin === 'auto') return <span className="pill mute" title="Derived from the tool schema">Auto</span>
  return <span className="pill mute" title="An expectation you stated">You</span>
}

/** Minimal markdown for chat text: **bold**, `code`, "- " bullets, blank-line paragraphs. No HTML injection. */
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**')) return <b key={i}>{p.slice(2, -2)}</b>
    if (p.startsWith('`') && p.endsWith('`')) return <code key={i}>{p.slice(1, -1)}</code>
    return <Fragment key={i}>{p}</Fragment>
  })
}
export function Md({ text }) {
  const blocks = [], lines = (text || '').split('\n')
  let list = null
  const flush = () => { if (list) { blocks.push({ t: 'ul', items: list }); list = null } }
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '')
    const li = line.match(/^\s*-\s+(.*)$/)
    if (li) { (list ||= []).push(li[1]); continue }
    if (list && /^\s{2,}\S/.test(line)) { list[list.length - 1] += ' ' + line.trim(); continue }
    flush()
    if (line.trim()) blocks.push({ t: 'p', text: line })
  }
  flush()
  return blocks.map((b, i) => b.t === 'ul'
    ? <ul key={i}>{b.items.map((x, j) => <li key={j}>{inline(x)}</li>)}</ul>
    : <p key={i}>{inline(b.text)}</p>)
}

/** FAIL | WARNING | PASS range with the minimum and the actual score marked. */
export function BaselineBar({ baseline, score }) {
  if (!baseline) return null
  const { minimum, fail_below } = baseline
  const pos = (n) => `${Math.max(0, Math.min(100, n))}%`
  return (
    <div className="bands-wrap">
      <div className="bands">
        <div className="band-fail" style={{ width: pos(fail_below) }} />
        <div className="band-warn" style={{ width: pos(minimum - fail_below) }} />
        <div className="band-pass" style={{ width: pos(100 - minimum) }} />
      </div>
      {score != null && <div className="mark" style={{ left: pos(score), top: -22 }}><b>{score}</b><i /></div>}
      <div className="band-legend">
        <span><i className="sw band-fail" />FAIL &lt; {fail_below}</span>
        <span><i className="sw band-warn" />WARNING {fail_below}–{minimum}</span>
        <span><i className="sw band-pass" />PASS ≥ {minimum}</span>
      </div>
    </div>
  )
}

export const Spinner = ({ size = 16 }) => (
  <svg className="spin" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><path d="M21 12a9 9 0 1 1-6.2-8.55" /></svg>
)
