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

const DEMO_NOTE =
  'This is a free demo. Accounts and documents are wiped whenever the server restarts, and it naps when idle (first load can take a minute). Avoid uploading anything sensitive.'

function useDemo() {
  const [demo, setDemo] = useState(false)
  useEffect(() => {
    api('/config')
      .then((c) => setDemo(Boolean(c.demo)))
      .catch(() => {})
  }, [])
  return demo
}

function Login({ onDone }) {
  const demo = useDemo()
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
          placeholder="Password (8+ characters)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          minLength={8}
        />
        {error && <p className="error">{error}</p>}
        <button type="submit">{mode === 'login' ? 'Sign in' : 'Create account'}</button>
        {demo && <p className="demo">{DEMO_NOTE}</p>}
        <button type="button" className="link" onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>
          {mode === 'login' ? 'New here? Create an account' : 'Have an account? Sign in'}
        </button>
      </form>
    </div>
  )
}

function Settings({ me, onClose, onChange }) {
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api('/me/api-key', { method: 'PUT', body: { api_key: key } })
      setKey('')
      await onChange()
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    await api('/me/api-key', { method: 'DELETE' })
    onChange()
  }

  return (
    <div className="overlay" onClick={onClose}>
      <form className="card modal" onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h2>Your Claude API key</h2>
        <p className="muted">
          DocSensei uses your own key to answer questions and read scanned documents, so you only pay Anthropic for what
          you use (usually a few cents a day). Get a key at{' '}
          <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noreferrer">
            console.anthropic.com
          </a>
          .
        </p>
        {me?.has_api_key && (
          <p className="saved">
            Saved key: <code>{me.api_key_hint}</code>{' '}
            <button type="button" className="link danger" onClick={remove}>
              Remove
            </button>
          </p>
        )}
        <input
          type="password"
          placeholder={me?.has_api_key ? 'Paste a new key to replace it' : 'sk-ant-...'}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          autoComplete="off"
          required
        />
        {error && <p className="error">{error}</p>}
        <small className="muted">Your key is checked with Anthropic, then stored encrypted. It is never shown again or shared.</small>
        <div className="row">
          <button type="button" className="ghost" onClick={onClose}>
            Close
          </button>
          <button type="submit" disabled={busy || key.length < 20}>
            {busy ? 'Checking…' : 'Save key'}
          </button>
        </div>
      </form>
    </div>
  )
}

function Sidebar({ docs, selected, setSelected, onUploaded, onDelete, onLogout, onSettings, me }) {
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
        <input ref={fileRef} type="file" accept=".pdf,.txt,.md,.png,.jpg,.jpeg,.webp" multiple hidden onChange={(e) => upload([...e.target.files])} />
        {busy ? 'Reading and indexing… scans and photos take up to a minute' : 'Drop PDFs or photos here, or click to upload'}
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
                {d.ocr ? ' · scanned' : ''}
              </small>
            </button>
            <button className="x" onClick={() => onDelete(d.id)} title="Delete">
              ×
            </button>
          </li>
        ))}
      </ul>
      <div className="foot">
        <button className="link" onClick={onSettings}>
          {me?.has_api_key ? 'API key ✓' : 'Add API key'}
        </button>
        <small className="muted">{me?.email}</small>
        <button className="link" onClick={onLogout}>
          Sign out
        </button>
      </div>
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

function Message({ msg, onSettings }) {
  const [open, setOpen] = useState(null)
  if (msg.role === 'user') return <div className="msg user">{msg.text}</div>
  return (
    <div className="msg bot">
      {msg.error && <p className="error">{msg.error}</p>}
      {msg.needsKey && (
        <button className="small" onClick={onSettings}>
          Add your API key
        </button>
      )}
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

function Chat({ docs, selected, me, onSettings }) {
  const demo = useDemo()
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
      setMessages((m) => [...m, { role: 'bot', text: res.answer, error: res.error, needsKey: res.needs_api_key, sources: res.sources, timing: res.timing_ms }])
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
      {me && !me.has_api_key && (
        <div className="banner">
          Add your Claude API key to get answers and read scanned documents.{' '}
          <button className="link" onClick={onSettings}>
            Add key
          </button>
        </div>
      )}
      {demo && <div className="banner demo-banner">Free demo: data resets when the server restarts.</div>}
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
          <Message key={i} msg={m} onSettings={onSettings} />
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
  const [me, setMe] = useState(null)
  const [showSettings, setShowSettings] = useState(false)

  async function loadMe() {
    try {
      setMe(await api('/me'))
    } catch {
      setAuthed(Boolean(getToken()))
    }
  }

  async function refresh() {
    try {
      setDocs(await api('/documents'))
    } catch {
      setAuthed(Boolean(getToken()))
    }
  }

  useEffect(() => {
    if (authed) {
      refresh()
      loadMe()
    }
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
        onLogout={async () => {
          await api('/auth/logout', { method: 'POST' }).catch(() => {})
          setToken(null)
          setAuthed(false)
          setDocs([])
          setMe(null)
        }}
        onSettings={() => setShowSettings(true)}
        me={me}
      />
      <Chat docs={docs} selected={selected} me={me} onSettings={() => setShowSettings(true)} />
      {showSettings && <Settings me={me} onClose={() => setShowSettings(false)} onChange={loadMe} />}
    </div>
  )
}
