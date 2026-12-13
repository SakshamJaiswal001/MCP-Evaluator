"""Stage 4: report generator. results.json -> report.html (single self-contained file)."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent

TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MCP Evaluation Report</title>
<style>
:root{--bg:#0b0d12;--panel:#12151c;--line:#232836;--text:#e8eaf0;--mut:#8b93a7;
--pass:#2fbf71;--warn:#f0a93b;--fail:#ef5b5b;--accent:#6d8cff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:880px;margin:0 auto;padding:32px 20px 28px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:22px;margin-bottom:18px}
h1{font-size:20px;margin:0}h2{font-size:15px;margin:0 0 14px;font-weight:600}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.sub{color:var(--mut);font-size:12px;letter-spacing:.06em;text-transform:uppercase;margin-top:4px}
.badge{padding:4px 12px;border-radius:999px;font-weight:600;font-size:13px;border:1px solid}
.b-PASS{color:var(--pass);border-color:var(--pass);background:#2fbf7114}
.b-WARNING{color:var(--warn);border-color:var(--warn);background:#f0a93b14}
.b-FAIL{color:var(--fail);border-color:var(--fail);background:#ef5b5b14}
.stats{display:flex;gap:48px;margin-top:20px;flex-wrap:wrap}
.big{font-size:34px;font-weight:650;line-height:1.1}.lbl{color:var(--mut);font-size:13px}
.reasons{margin-top:14px;color:var(--mut);font-size:13px}
.bar{margin:0 0 16px}.bar .row{display:flex;justify-content:space-between;font-size:14px;margin-bottom:5px}
.bar .row span:last-child{color:var(--mut)}
.track{height:8px;background:#1b2030;border-radius:99px;overflow:hidden}
.fill{height:100%;border-radius:99px}
.hint{color:var(--mut);font-size:12px;margin-top:2px}
.disc{border-top:1px solid var(--line);padding:12px 0}.disc:first-of-type{border-top:0;padding-top:0}
.tag{display:inline-block;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px;margin-right:8px;text-transform:uppercase}
.t-warning{background:#f0a93b22;color:var(--warn)}.t-critical{background:#ef5b5b22;color:var(--fail)}
.kv{color:var(--mut);font-size:13px;margin-top:4px}.kv code{color:var(--text)}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;background:#0b0d12;padding:1px 6px;border-radius:5px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th{text-align:left;color:var(--mut);font-weight:500;padding:8px 8px 8px 0;border-bottom:1px solid var(--line)}
td{padding:9px 8px 9px 0;border-bottom:1px solid #1a1e2b;vertical-align:top}
.ok{color:var(--pass)}.no{color:var(--fail)}.skip{color:var(--mut)}
.eff{display:flex;gap:56px;flex-wrap:wrap}
.note{color:var(--mut);font-size:12px;margin-top:18px}
@media(max-width:560px){.stats,.eff{gap:28px}}
</style></head><body><div class="wrap" id="app"></div>
<script>
const R = __RESULTS__;
const $ = (h)=>{const d=document.createElement('div');d.innerHTML=h.trim();return d.firstChild};
const esc = s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const col = p => p>=.9?'var(--pass)':p>=.7?'var(--warn)':'var(--fail)';
const fmt = v => v==null?'':(typeof v==='string'?v:JSON.stringify(v));
const app = document.getElementById('app');
const S = R.summary;

app.appendChild($(`<div class="card">
  <div class="top"><div><h1>MCP Evaluation Report</h1><div class="sub">${esc(R.target)}</div></div>
  <span class="badge b-${R.flag}">${R.flag}</span></div>
  <div class="stats">
    <div><div class="big">${R.overall_score}/100</div><div class="lbl">Overall score</div></div>
    <div><div class="big">${S.tests_passed}/${S.tests_total}</div><div class="lbl">Tests passed</div></div>
  </div>
  <div class="reasons">${R.flag_reasons.map(esc).join(' · ')}</div></div>`));

const cats = Object.entries(R.categories);
app.appendChild($(`<div class="card"><h2>Performance breakdown</h2>${cats.map(([k,c])=>c.performance==null?`
  <div class="bar"><div class="row"><span style="text-transform:capitalize">${k}
  <span style="color:var(--mut);font-size:12px">&nbsp;configured weight ${c.configured_weight}</span></span>
  <span>not measured</span></div><div class="track"></div>
  <div class="hint">${esc(c.detail)}. Its weight was redistributed to measured categories.</div></div>`:`
  <div class="bar"><div class="row"><span style="text-transform:capitalize">${k}
  <span style="color:var(--mut);font-size:12px">&nbsp;weight ${c.weight}</span></span>
  <span>${(c.performance*100).toFixed(0)}% &nbsp;·&nbsp; ${c.points}/${c.weight} pts</span></div>
  <div class="track"><div class="fill" style="width:${c.performance*100}%;background:${col(c.performance)}"></div></div>
  <div class="hint">${esc(c.detail)}</div></div>`).join('')}</div>`));

const D = R.discrepancies;
app.appendChild($(`<div class="card"><h2>Detected discrepancies
  <span class="tag t-warning">${D.length} found</span></h2>
  ${D.length?D.map(d=>`<div class="disc"><span class="tag t-${d.severity}">${d.severity}</span><b>${esc(d.test)}</b>
   <span style="color:var(--mut)"> · ${esc(d.category)}</span>
   <div class="kv">${esc(d.message)}</div>
   ${d.expected!=null?`<div class="kv">Expected: <code>${esc(fmt(d.expected).slice(0,140))}</code></div>`:''}
   ${d.actual!=null?`<div class="kv">Actual: <code>${esc(fmt(d.actual).slice(0,140))}</code></div>`:''}
   ${d.suggestion?`<div class="kv">Suggested fix: ${esc(d.suggestion)}</div>`:''}</div>`).join('')
   :'<div class="kv">None. Every check passed.</div>'}</div>`));

app.appendChild($(`<div class="card"><h2>Efficiency</h2><div class="eff">
  <div><div class="big">${S.avg_ms==null?'n/a':(S.avg_ms/1000).toFixed(2)+'s'}</div><div class="lbl">Average response time</div></div>
  <div><div class="big">${(S.success_rate*100).toFixed(0)}%</div><div class="lbl">Calls completed without protocol failure</div></div>
  <div><div class="big">${R.thresholds.max_response_ms} ms</div><div class="lbl">Target per response</div></div></div></div>`));

app.appendChild($(`<div class="card"><h2>All tests</h2><table><thead><tr>
  <th></th><th>Test</th><th>Category</th><th>Tool</th><th>ms</th><th>Result</th></tr></thead><tbody>
  ${R.tests.map(t=>`<tr><td class="${t.skipped?'skip':t.passed?'ok':'no'}">${t.skipped?'–':t.passed?'✓':'✗'}</td>
  <td>${esc(t.name)}</td><td>${esc(t.category)}</td><td><code>${esc(t.tool)}</code></td>
  <td>${t.avg_ms==null?'':Math.round(t.avg_ms)}</td><td>${esc(t.detail)}</td></tr>`).join('')}
  </tbody></table></div>`));

app.appendChild($(`<div class="card"><h2>Tools discovered</h2><table><tbody>
  ${R.tools.map(t=>`<tr><td><code>${esc(t.name)}</code></td><td>${esc(t.description)}</td>
  <td>${t.blocked?'<span class="no">blocked</span>':''}</td></tr>`).join('')}</tbody></table>
  <div class="note">Scores are computed from deterministic checks against the expectations in config.json
  (S = Σ weight × performance). Real results from a real run; no placeholder values.</div></div>`));
const sendH=()=>{try{parent.postMessage({mcpReportHeight:document.getElementById('app').offsetHeight+2},'*')}catch(e){}};
sendH();addEventListener('load',sendH);addEventListener('resize',sendH);
</script></body></html>
"""


def render_html(data: dict) -> str:
    """Self-contained report page for a results dict."""
    payload = json.dumps(data).replace("</", "<\\/")  # keep </script> safe
    return TEMPLATE.replace("__RESULTS__", payload)


def build(results_path: Path, out_path: Path):
    out_path.write_text(render_html(json.loads(results_path.read_text(encoding="utf-8"))), encoding="utf-8")


def main():
    res = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results.json"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "report.html"
    build(res, out)
    print(f"[report] wrote {out.name}")


if __name__ == "__main__":
    main()
