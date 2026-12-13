// Thin wrapper over the Flask API. Every call returns parsed JSON or throws an Error with a readable message.
async function j(url, opts) {
  const r = await fetch(url, opts)
  const data = await r.json().catch(() => ({}))
  if (!r.ok && !data.messages) throw new Error(data.error || `${r.status} ${r.statusText}`)
  return data
}
const post = (url, body) =>
  j(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const api = {
  health: () => j('/api/health'),
  start: () => j('/api/start', { method: 'POST' }),
  message: (sid, text, attachment) => post('/api/message', { sid, text, attachment }),
  run: (sid, config) => post('/api/run', { sid, config }),
  upload: (sid, file) => {
    const fd = new FormData()
    fd.append('sid', sid)
    fd.append('file', file)
    return j('/api/upload', { method: 'POST', body: fd })
  },
  progress: (sid, since) => j(`/api/progress/${sid}?since=${since}`),
  runs: () => j('/api/runs'),
  runDetail: (id) => j(`/api/runs/${id}`),
  exportUrl: (id, format) => `/api/runs/${id}/export?format=${format}`,
}
