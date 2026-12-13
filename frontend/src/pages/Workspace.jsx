import { Plug, ArrowRight } from 'lucide-react'
import Chat from '../Chat'
import { useApp, go } from '../store'
import { BaselineBar, Flag, Stat } from '../ui'
import { LiveList } from './Evaluations'

export default function Workspace() {
  const { snap, busy, events, llm } = useApp()
  const cfg = snap.config
  const connected = snap.tools.length > 0
  const cases = cfg?.test_cases || []
  const agentCases = cases.filter((c) => c.origin === 'generated').length

  return (
    <div className="page">
      <div className="page-head">
        <h1>Evaluation workspace</h1>
        <p>Drop in an MCP server and talk to the agent. It asks what matters, writes tests, runs them and scores the result.</p>
      </div>
      <div className="ws">
        <Chat />
        <aside className="side">
          {!llm && (
            <div className="notice"><b>Keyword mode.</b> Add <code>GROQ_API_KEY</code> to <code>env.txt</code> and restart so the agent can write smarter tests and read your expected answers.</div>
          )}
          <div className="card">
            <div className="eyebrow">Target server</div>
            {connected ? (
              <>
                <div className="target-name">{snap.target}</div>
                <div className="muted" style={{ marginBottom: 10 }}>
                  <span className="pill pass">Connected</span> &nbsp;{snap.tools.length} tools discovered · read-only
                </div>
                <div>{snap.tools.slice(0, 8).map((t) => <span key={t.name} className="tooltag">{t.name}</span>)}</div>
                <button className="btn sm ghost" style={{ paddingLeft: 0 }} onClick={() => go('#/servers')}>View tools <ArrowRight size={14} /></button>
              </>
            ) : (
              <div className="muted" style={{ padding: '10px 0 4px' }}>
                <Plug size={18} style={{ verticalAlign: -3 }} /> Nothing connected yet. Send a URL, a command like <code>python server.py</code>, or attach a file.
              </div>
            )}
          </div>

          <div className="grid g2">
            <Stat k="Available tools" v={snap.tools.length} />
            <Stat k="Test cases" v={cases.length} s={agentCases ? `${agentCases} agent-written` : undefined} />
          </div>

          {cfg?.baseline && (
            <div className="card">
              <div className="eyebrow">Baseline score</div>
              <div style={{ fontSize: 26, fontWeight: 650, margin: '4px 0 2px' }}>{cfg.baseline.minimum}<span className="muted" style={{ fontSize: 14, fontWeight: 400 }}> minimum</span></div>
              <BaselineBar baseline={cfg.baseline} score={snap.results?.overall_score} />
              <div className="hint">{cfg.baseline.mode === 'user' ? 'Set by you. ' : 'Decided by the agent. '}{cfg.baseline.rationale}</div>
              <button className="btn sm" style={{ marginTop: 10 }} onClick={() => go('#/suites')}>Review test suite</button>
            </div>
          )}

          {snap.results && !busy && (
            <div className="card">
              <div className="eyebrow">Last evaluation</div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, margin: '6px 0' }}>
                <span style={{ fontSize: 30, fontWeight: 650 }}>{snap.results.overall_score}</span><Flag flag={snap.results.flag} />
              </div>
              <button className="btn sm" onClick={() => go('#/evaluations')}>Open report</button>
            </div>
          )}

          {busy === 'run' && (
            <div className="card"><div className="eyebrow" style={{ marginBottom: 6 }}>Live execution</div>
              <LiveList events={events} cases={cases} compact /></div>
          )}
        </aside>
      </div>
    </div>
  )
}
