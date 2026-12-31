import { useEffect, useRef, useState } from 'react'
import { api, getToken, setToken } from './api'
import './App.css'

const TYPE_LABELS = {
  insurance: 'Insurance',
  lease: 'Lease',
  medical_bill: 'Medical bill',
  loan: 'Loan',
  employment: 'Employment',
  government: 'Government letter',
  warranty: 'Warranty',
  utility_bill: 'Phone or utility bill',
  credit_card: 'Credit card',
  other: 'Other',
}

const SUGGESTIONS = [
  'What is my deductible?',
  'When is my next payment due and how much is it?',
  'What happens if I pay late?',
  'List every deadline in my documents.',
]

function Login({ onDone }) {
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  async function submit(e) {
    e.preventDefault()
    setError('')
    try {
      const { token } = await api(`/auth/${mode}`, { method: 'POST', body: { email, password } })
      setToken(token)
      onDone()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="login">
      <form onSubmit={submit} className="card">
        <h1>
          Doc<span>Sensei</span>
        </h1>
        <p className="muted">Upload your leases, policies and bills. Ask anything, get answers with sources.</p>
        <input type="email" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <input
          type="password"
          placeholder="Password (6+ characters)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          minLength={6}
        />
        {error && <p className="error">{error}</p>}
        <button type="submit">{mode === 'login' ? 'Sign in' : 'Create account'}</button>
        <button type="button" className="link" onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>
          {mode === 'login' ? 'New here? Create an account' : 'Have an account? Sign in'}
        </button>
      </form>
    </div>
  )
}

function Sidebar({ docs, selected, setSelected, onUploaded, onDelete, onLogout }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [docType, setDocType] = useState('')
  const fileRef = useRef(null)

  async function upload(files) {
    setError('')
    setBusy(true)
    try {
      for (const file of files) {
        const form = new FormData()
        form.append('file', file)
        if (docType) form.append('doc_type', docType)
        await api('/documents', { method: 'POST', form })
      }
      onUploaded()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const toggle = (id) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])

  return (
    <aside className="sidebar">
      <div className="brand">
        Doc<span>Sensei</span>
      </div>

      <label
        className={`drop ${busy ? 'busy' : ''}`}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          upload([...e.dataTransfer.files])
        }}
      >
        <input ref={fileRef} type="file" accept=".pdf,.txt,.md" multiple hidden onChange={(e) => upload([...e.target.files])} />
        {busy ? 'Reading and indexing…' : 'Drop PDFs here or click to upload'}
      </label>
      <select value={docType} onChange={(e) => setDocType(e.target.value)}>
        <option value="">Detect type automatically</option>
        {Object.entries(TYPE_LABELS).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
      {error && <p className="error">{error}</p>}

      <div className="doc-head">
        <span>Your documents</span>
        {selected.length > 0 && (
          <button className="link" onClick={() => setSelected([])}>
            Search all
          </button>
        )}
      </div>
      <ul className="docs">
        {docs.length === 0 && <li className="muted">Nothing uploaded yet.</li>}
        {docs.map((d) => (
          <li key={d.id} className={selected.includes(d.id) ? 'on' : ''}>
            <button className="doc" onClick={() => toggle(d.id)} title="Limit questions to this document">
              <strong>{d.filename}</strong>
              <small>
                {TYPE_LABELS[d.doc_type] ?? d.doc_type} · {d.pages} {d.pages === 1 ? 'page' : 'pages'}
              </small>
            </button>
            <button className="x" onClick={() => onDelete(d.id)} title="Delete">
              ×
            </button>
          </li>
        ))}
      </ul>
      <button className="link logout" onClick={onLogout}>
        Sign out
      </button>
    </aside>
  )
}

// Turn "[2]" markers in the answer into clickable chips that open that source.
function AnswerText({ text, onCite }) {
  const parts = text.split(/(\[\d+\])/g)
  return (
    <p className="answer">
      {parts.map((p, i) => {
        const m = p.match(/^\[(\d+)\]$/)
        return m ? (
          <button key={i} className="cite" onClick={() => onCite(Number(m[1]))}>
            {m[1]}
          </button>
        ) : (
          <span key={i}>{p}</span>
        )
      })}
    </p>
  )
}

function Message({ msg }) {
  const [open, setOpen] = useState(null)
  if (msg.role === 'user') return <div className="msg user">{msg.text}</div>
  return (
    <div className="msg bot">
      {msg.error && <p className="error">{msg.error}</p>}
      {msg.text && <AnswerText text={msg.text} onCite={(n) => setOpen(open === n ? null : n)} />}
      {msg.sources?.length > 0 && (
        <div className="sources">
          {msg.sources.map((s) => (
            <button key={s.n} className={`src ${open === s.n ? 'on' : ''}`} onClick={() => setOpen(open === s.n ? null : s.n)}>
              [{s.n}] {s.filename} · p.{s.page}
            </button>
          ))}
        </div>
      )}
      {open && (
        <blockquote className="quote">
          <small>
            {msg.sources[open - 1].filename}, page {msg.sources[open - 1].page}
          </small>
          {msg.sources[open - 1].text}
        </blockquote>
      )}
      {msg.timing && (
        <small className="muted timing">
          retrieval {msg.timing.retrieval} ms · answer {msg.timing.generation} ms
        </small>
      )}
    </div>
  )
}

function Chat({ docs, selected }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages])

  async function ask(question) {
    if (!question.trim() || busy) return
    setInput('')
    const history = messages
      .filter((m) => m.text)
      .slice(-6)
      .map((m) => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.text }))
    setMessages((m) => [...m, { role: 'user', text: question }])
    setBusy(true)
    try {
      const res = await api('/ask', {
        method: 'POST',
        body: { question, doc_ids: selected.length ? selected : null, history },
      })
      setMessages((m) => [...m, { role: 'bot', text: res.answer, error: res.error, sources: res.sources, timing: res.timing_ms }])
    } catch (err) {
      setMessages((m) => [...m, { role: 'bot', error: err.message }])
    } finally {
      setBusy(false)
    }
  }

  const scope = selected.length
    ? `Asking about ${selected.length} selected ${selected.length === 1 ? 'document' : 'documents'}`
    : `Asking across all ${docs.length} documents`

  return (
    <main className="chat">
      <div className="thread">
        {messages.length === 0 && (
          <div className="empty">
            <h2>Ask about your documents</h2>
            <p className="muted">Every answer links back to the exact passage it came from.</p>
            <div className="suggest">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => ask(s)} disabled={!docs.length}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <Message key={i} msg={m} />
        ))}
        {busy && <div className="msg bot muted">Reading your documents…</div>}
        <div ref={endRef} />
      </div>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          ask(input)
        }}
      >
        <small className="muted">{scope}</small>
        <div>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={docs.length ? 'e.g. Am I covered if my laptop is stolen?' : 'Upload a document to start'}
            disabled={!docs.length}
          />
          <button type="submit" disabled={busy || !input.trim()}>
            Ask
          </button>
        </div>
      </form>
    </main>
  )
}

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()))
  const [docs, setDocs] = useState([])
  const [selected, setSelected] = useState([])

  async function refresh() {
    try {
      setDocs(await api('/documents'))
    } catch {
      setAuthed(Boolean(getToken()))
    }
  }

  useEffect(() => {
    if (authed) refresh()
  }, [authed])

  async function remove(id) {
    await api(`/documents/${id}`, { method: 'DELETE' })
    setSelected((s) => s.filter((x) => x !== id))
    refresh()
  }

  if (!authed) return <Login onDone={() => setAuthed(true)} />

  return (
    <div className="app">
      <Sidebar
        docs={docs}
        selected={selected}
        setSelected={setSelected}
        onUploaded={refresh}
        onDelete={remove}
        onLogout={() => {
          setToken(null)
          setAuthed(false)
          setDocs([])
        }}
      />
      <Chat docs={docs} selected={selected} />
    </div>
  )
}
