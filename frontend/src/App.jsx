import { LayoutDashboard, Plug, FlaskConical, BarChart3, History as HistoryIcon, Activity, ShieldCheck } from 'lucide-react'
import { AppProvider, useApp, useRoute, go } from './store'
import Workspace from './pages/Workspace'
import Servers from './pages/Servers'
import Suites from './pages/Suites'
import Evaluations from './pages/Evaluations'
import History from './pages/History'

const NAV = [
  ['workspace', 'Overview', LayoutDashboard],
  ['servers', 'MCP servers', Plug],
  ['suites', 'Test suites', FlaskConical],
  ['evaluations', 'Evaluations', BarChart3],
  ['history', 'History', HistoryIcon],
]

function Shell() {
  const { page } = useRoute()
  const { snap, busy, llm, fatal } = useApp()
  const status = fatal ? ['fail', 'API unreachable'] : busy === 'run' ? ['info', 'Running tests'] : ['pass', 'System ready']
  const Page = { workspace: Workspace, servers: Servers, suites: Suites, evaluations: Evaluations, history: History }[page] || Workspace
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand"><div className="brand-mark"><Activity size={18} /></div>MCP Evaluator</div>
        <div className="top-right">
          <span className={`pill ${llm ? 'info' : 'mute'}`} title={llm ? 'Groq writes tests and answers questions' : 'Set GROQ_API_KEY in env.txt for LLM features'}>
            {llm ? 'Groq connected' : 'Keyword mode'}
          </span>
          <span className={`pill ${status[0]}`}>{status[1]}</span>
        </div>
      </header>
      <nav className="sidebar">
        <div className="nav-label">Workspace</div>
        {NAV.map(([id, label, Icon]) => (
          <button key={id} className={`nav-item ${page === id ? 'active' : ''}`} onClick={() => go(`#/${id}`)}>
            <Icon size={17} />{label}
          </button>
        ))}
        <div className="nav-spacer" />
        <div className="nav-label" style={{ paddingTop: 14 }}>Connections</div>
        <div className="conn"><span className={`dot ${snap.tools.length ? 'on' : ''}`} />
          <span className="name">{snap.tools.length ? snap.target : 'No server connected'}</span></div>
        <div className="sec-note"><ShieldCheck size={15} />
          <span>Servers under test run with an isolated environment. They cannot read your API key.</span></div>
      </nav>
      <main className="main">
        {fatal ? <div className="empty"><h3>{fatal}</h3></div> : <Page />}
      </main>
    </div>
  )
}

export default function App() {
  return <AppProvider><Shell /></AppProvider>
}
