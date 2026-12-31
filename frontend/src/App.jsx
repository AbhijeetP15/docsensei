import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, getToken, setToken } from './api'
import './App.css'

// Each document type gets a folder colour and a short tab label.
const TYPES = {
  insurance: { label: 'Insurance', tab: 'INS', color: '#2f6fdb' },
  lease: { label: 'Lease', tab: 'LEASE', color: '#2c8a5a' },
  medical_bill: { label: 'Medical bill', tab: 'MED', color: '#d9432a' },
  loan: { label: 'Loan', tab: 'LOAN', color: '#7a4fd1' },
  employment: { label: 'Employment', tab: 'JOB', color: '#c27c0e' },
  government: { label: 'Government letter', tab: 'GOV', color: '#1b1f3b' },
  warranty: { label: 'Warranty', tab: 'WRNTY', color: '#0e8a8a' },
  utility_bill: { label: 'Phone or utility bill', tab: 'BILL', color: '#c2417a' },
  credit_card: { label: 'Credit card', tab: 'CARD', color: '#5a6b14' },
  other: { label: 'Other', tab: 'DOC', color: '#6c6f86' },
}
const typeOf = (t) => TYPES[t] ?? TYPES.other

const SUGGESTIONS = [
  'What is my deductible?',
  'List every deadline in my documents.',
  'What happens if I pay late?',
  'What is not covered?',
]

const DEMO_NOTE =
  'This is a free demo. Accounts and documents are wiped whenever the server restarts, and it naps when idle, so the first load can take a minute. Please don’t upload anything sensitive.'

function useDemo() {
  const [demo, setDemo] = useState(false)
  useEffect(() => {
    api('/config')
      .then((c) => setDemo(Boolean(c.demo)))
      .catch(() => {})
  }, [])
  return demo
}

// Tilt an element toward the pointer, like picking up a sheet of paper.
function useTilt(max = 6) {
  const ref = useRef(null)
  const onPointerMove = useCallback(
    (e) => {
      const el = ref.current
      if (!el || matchMedia('(prefers-reduced-motion: reduce)').matches) return
      const r = el.getBoundingClientRect()
      const x = (e.clientX - r.left) / r.width - 0.5
      const y = (e.clientY - r.top) / r.height - 0.5
      el.style.setProperty('--ry', `${x * max}deg`)
      el.style.setProperty('--rx', `${-y * max}deg`)
    },
    [max],
  )
  const onPointerLeave = useCallback(() => {
    ref.current?.style.setProperty('--ry', '0deg')
    ref.current?.style.setProperty('--rx', '0deg')
  }, [])
  return { ref, onPointerMove, onPointerLeave }
}

/* ---------------- Sign in ---------------- */

function Login({ onDone }) {
  const demo = useDemo()
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const tilt = useTilt(5)

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const { token } = await api(`/auth/${mode}`, { method: 'POST', body: { email, password } })
      setToken(token)
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <section className="pitch">
        <div className="brand big">
          Doc<span>Sensei</span>
        </div>
        <h1>
          Read the <em>fine print.</em>
          <br />
          Fast.
        </h1>
        <p>
          Drop in your lease, insurance policy, medical bill or that letter from the IRS. Ask anything in plain English.
          Every answer points to the exact line it came from.
        </p>
        <ul className="pitch-steps">
          <li>
            <b>1</b> Make an account
          </li>
          <li>
            <b>2</b> Add your Claude API key
          </li>
          <li>
            <b>3</b> Upload and ask
          </li>
        </ul>
      </section>

      <form onSubmit={submit} className="sheet signin" {...tilt}>
        <span className="clip" aria-hidden />
        <h2>{mode === 'login' ? 'Welcome back' : 'Start your folder'}</h2>
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        </label>
        <label>
          Password <small>8+ characters</small>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" className="btn" disabled={busy}>
          {busy ? 'One moment…' : mode === 'login' ? 'Sign in' : 'Create account'}
        </button>
        <button type="button" className="textlink" onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>
          {mode === 'login' ? 'New here? Create an account' : 'Have an account? Sign in'}
        </button>
        {demo && <p className="demo-note">{DEMO_NOTE}</p>}
      </form>
    </div>
  )
}

/* ---------------- API key dialog ---------------- */

function KeyDialog({ me, onClose, onChange }) {
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ref = useRef(null)

  useEffect(() => {
    ref.current?.showModal()
  }, [])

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
    <dialog ref={ref} className="keydialog" onClose={onClose} onClick={(e) => e.target === ref.current && onClose()}>
      <form onSubmit={save}>
        <button type="button" className="close" aria-label="Close" onClick={onClose}>
          ×
        </button>
        <h2>Your Claude API key</h2>
        <p>
          DocSensei answers with your own key, so you pay Anthropic only for what you use, usually a few cents a day. Get
          one at{' '}
          <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noreferrer">
            console.anthropic.com
          </a>
          .
        </p>
        {me?.has_api_key && (
          <p className="saved">
            <span className="stamp small">Saved</span> <code>{me.api_key_hint}</code>
            <button type="button" className="textlink danger" onClick={remove}>
              Remove
            </button>
          </p>
        )}
        <label>
          {me?.has_api_key ? 'Replace it' : 'Paste your key'}
          <input
            type="password"
            placeholder="sk-ant-…"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            autoComplete="off"
            required
          />
        </label>
        {error && <p className="error">{error}</p>}
        <small className="muted">We check it with Anthropic, then store it encrypted. It is never shown again.</small>
        <div className="row">
          <button type="submit" className="btn" disabled={busy || key.length < 20}>
            {busy ? 'Checking with Anthropic…' : 'Save key'}
          </button>
        </div>
      </form>
    </dialog>
  )
}

/* ---------------- The document tray ---------------- */

function Folder({ doc, state, selected, onToggle, onDelete, index }) {
  const t = typeOf(doc.doc_type)
  return (
    <li
      className={`folder ${state} ${selected ? 'picked' : ''}`}
      style={{ '--c': t.color, '--i': index }}
      title={`${doc.filename} · ${t.label}`}
    >
      <button className="folder-body" onClick={onToggle} aria-pressed={selected}>
        <span className="folder-tab">{t.tab}</span>
        <span className="folder-sheet" aria-hidden />
        <span className="folder-front">
          <strong>{doc.filename.replace(/\.(pdf|txt|md|png|jpe?g|webp)$/i, '').replace(/[_-]+/g, ' ')}</strong>
          <small>
            {t.label} · {doc.pages} {doc.pages === 1 ? 'page' : 'pages'}
            {doc.ocr ? ' · scanned' : ''}
          </small>
        </span>
        {selected && (
          <span className="check" aria-hidden>
            ✓
          </span>
        )}
      </button>
      <button className="folder-x" onClick={onDelete} aria-label={`Delete ${doc.filename}`}>
        ×
      </button>
    </li>
  )
}

function Tray({ docs, selected, setSelected, cited, onUploaded, onDelete }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [over, setOver] = useState(false)
  const fileRef = useRef(null)
  const uploadRef = useRef(null)

  async function upload(files) {
    if (!files.length) return
    setError('')
    try {
      for (const [i, file] of files.entries()) {
        setBusy(files.length > 1 ? `Filing ${i + 1} of ${files.length}: ${file.name}` : `Filing ${file.name}`)
        const form = new FormData()
        form.append('file', file)
        await api('/documents', { method: 'POST', form })
        await onUploaded()
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy('')
      if (fileRef.current) fileRef.current.value = ''
    }
  }
  useEffect(() => {
    uploadRef.current = upload
  })

  // Let people drop files anywhere on the page.
  useEffect(() => {
    let depth = 0
    const enter = (e) => {
      if (![...(e.dataTransfer?.types || [])].includes('Files')) return
      depth++
      setOver(true)
    }
    const leave = () => {
      depth = Math.max(0, depth - 1)
      if (!depth) setOver(false)
    }
    const drop = (e) => {
      e.preventDefault()
      depth = 0
      setOver(false)
      if (e.dataTransfer?.files.length) uploadRef.current([...e.dataTransfer.files])
    }
    const prevent = (e) => e.preventDefault()
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragleave', leave)
    window.addEventListener('dragover', prevent)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('dragover', prevent)
      window.removeEventListener('drop', drop)
    }
  }, [])

  const toggle = (id) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])
  const stateOf = (id) => (!cited ? '' : cited.has(id) ? 'hit' : 'miss')

  return (
    <section className="tray" aria-label="Your documents">
      <div className="tray-head">
        <h2>
          Your folder <small>{docs.length}</small>
        </h2>
        <p>
          {cited
            ? 'Highlighted: the documents the last answer came from. '
            : selected.length
              ? `Asking about ${selected.length} picked ${selected.length === 1 ? 'document' : 'documents'}. `
              : 'Pick a document to ask about just that one. '}
          {selected.length > 0 && (
            <button className="textlink" onClick={() => setSelected([])}>
              Ask about all
            </button>
          )}
        </p>
      </div>
      <div className="trayscroll">
        <ul className="folders">
          {docs.map((d, i) => (
            <Folder
              key={d.id}
              doc={d}
              index={i}
              state={stateOf(d.id)}
              selected={selected.includes(d.id)}
              onToggle={() => toggle(d.id)}
              onDelete={() => onDelete(d.id)}
            />
          ))}
          <li className={`folder add ${busy ? 'busy' : ''}`}>
            <label className="folder-body">
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.txt,.md,.png,.jpg,.jpeg,.webp"
                multiple
                hidden
                onChange={(e) => upload([...e.target.files])}
              />
              <span className="plus" aria-hidden>
                +
              </span>
              <span className="add-text">{busy ? 'Reading…' : 'Add a PDF or photo'}</span>
            </label>
          </li>
        </ul>
      </div>
      {busy && <p className="status">{busy}. Scans and photos can take up to a minute.</p>}
      {error && <p className="error">{error}</p>}
      {over && (
        <div className="dropveil" aria-hidden>
          <span>Drop it in your folder</span>
        </div>
      )}
    </section>
  )
}

/* ---------------- Answers ---------------- */

// Highlight money, percentages and dates in answers, and turn [2] into a citation.
const MARK_RE =
  /(\[\d+\]|\$\d[\d,]*(?:\.\d{2})?|\b\d+(?:\.\d+)?%|\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}(?:, \d{4})?)/g

function AnswerText({ text, onCite }) {
  const parts = text.split(MARK_RE)
  return (
    <p className="answer">
      {parts.map((p, i) => {
        if (!p) return null
        const cite = p.match(/^\[(\d+)\]$/)
        if (cite)
          return (
            <button key={i} className="cite" onClick={() => onCite(Number(cite[1]))} aria-label={`Open source ${cite[1]}`}>
              {cite[1]}
            </button>
          )
        if (i % 2 === 1)
          return (
            <mark key={i} style={{ '--d': `${300 + (i % 9) * 80}ms` }}>
              {p}
            </mark>
          )
        return <span key={i}>{p}</span>
      })}
    </p>
  )
}

function Turn({ msg, onCite, onSettings }) {
  if (msg.role === 'user')
    return (
      <div className="turn ask">
        <p>{msg.text}</p>
      </div>
    )
  return (
    <div className="turn reply">
      {msg.error && <p className="error">{msg.error}</p>}
      {msg.needsKey && (
        <button className="btn small" onClick={onSettings}>
          Add your API key
        </button>
      )}
      {msg.text && <AnswerText text={msg.text} onCite={(n) => onCite(msg, n)} />}
      {msg.sources?.length > 0 && (
        <div className="sources">
          <span>Sources</span>
          {msg.sources.map((s) => (
            <button key={s.n} className="source" style={{ '--c': typeOf(s.doc_type).color }} onClick={() => onCite(msg, s.n)}>
              <b>{s.n}</b> {s.filename} <small>p.{s.page}</small>
            </button>
          ))}
        </div>
      )}
      {msg.timing && (
        <small className="timing">
          found in {Math.round(msg.timing.retrieval)} ms · answered in {(msg.timing.generation / 1000).toFixed(1)} s
        </small>
      )}
    </div>
  )
}

const STOP = new Set(['what', 'when', 'does', 'have', 'with', 'about', 'there', 'this', 'that', 'from', 'will', 'much', 'many', 'your', 'list', 'every', 'documents'])

// The quoted passage, shown as a sheet of paper with words from the question highlighted.
function SourceSheet({ source, question, onClose }) {
  const ref = useRef(null)
  const tilt = useTilt(7)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  const t = typeOf(source.doc_type)

  const re = useMemo(() => {
    const words = [...new Set((question || '').toLowerCase().match(/[a-z0-9$%]{4,}/g) || [])].filter((w) => !STOP.has(w))
    if (!words.length) return null
    return new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi')
  }, [question])
  const parts = re ? source.text.split(re) : [source.text]

  return (
    <dialog ref={ref} className="sheetdialog" onClose={onClose} onClick={(e) => e.target === ref.current && onClose()}>
      <div className="paper" style={{ '--c': t.color }} {...tilt}>
        <button className="close" aria-label="Close" onClick={onClose}>
          ×
        </button>
        <header>
          <span className="stamp">p. {source.page}</span>
          <small>
            {t.label} · source {source.n}
          </small>
          <h2>{source.filename}</h2>
        </header>
        <blockquote>
          {parts.map((p, i) =>
            re && i % 2 === 1 ? (
              <mark key={i} style={{ '--d': `${250 + (i % 9) * 70}ms` }}>
                {p}
              </mark>
            ) : (
              <span key={i}>{p}</span>
            ),
          )}
        </blockquote>
      </div>
    </dialog>
  )
}

function Reading() {
  return (
    <div className="turn reply reading" role="status">
      <span className="flip" aria-hidden>
        <i />
        <i />
        <i />
      </span>
      Reading your documents…
    </div>
  )
}

/* ---------------- Main screen ---------------- */

function Desk({ me, docs, refresh, loadMe, onLogout }) {
  const demo = useDemo()
  const [selected, setSelected] = useState([])
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState(null) // { source, question }
  const [showKey, setShowKey] = useState(false)
  const endRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    if (messages.length) endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, busy])

  // The last answer's sources light up their documents in the tray.
  const lastBot = [...messages].reverse().find((m) => m.role === 'bot' && m.sources?.length)
  const cited = lastBot ? new Set(lastBot.sources.map((s) => s.doc_id)) : null

  async function ask(question) {
    question = question.trim()
    if (!question || busy) return
    setInput('')
    const history = messages
      .filter((m) => m.text)
      .slice(-6)
      .map((m) => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.text }))
    setMessages((m) => [...m, { role: 'user', text: question }])
    setBusy(true)
    try {
      const res = await api('/ask', { method: 'POST', body: { question, doc_ids: selected.length ? selected : null, history } })
      setMessages((m) => [
        ...m,
        { role: 'bot', question, text: res.answer, error: res.error, needsKey: res.needs_api_key, sources: res.sources, timing: res.timing_ms },
      ])
    } catch (err) {
      setMessages((m) => [...m, { role: 'bot', error: err.message }])
    } finally {
      setBusy(false)
      inputRef.current?.focus()
    }
  }

  async function remove(id) {
    await api(`/documents/${id}`, { method: 'DELETE' })
    setSelected((s) => s.filter((x) => x !== id))
    refresh()
  }

  const empty = messages.length === 0

  return (
    <div className="desk">
      <header className="top">
        <div className="brand">
          Doc<span>Sensei</span>
        </div>
        <nav>
          <button className={`keypill ${me?.has_api_key ? 'ok' : ''}`} onClick={() => setShowKey(true)}>
            <i aria-hidden /> {me?.has_api_key ? 'API key saved' : 'Add API key'}
          </button>
          <span className="who">{me?.email}</span>
          <button className="textlink" onClick={onLogout}>
            Sign out
          </button>
        </nav>
      </header>

      {(demo || (me && !me.has_api_key)) && (
        <div className="notes">
          {me && !me.has_api_key && (
            <p className="note">
              Add your Claude API key to get answers and read scans.{' '}
              <button className="textlink" onClick={() => setShowKey(true)}>
                Add it now
              </button>
            </p>
          )}
          {demo && <p className="note quiet">Free demo: accounts and documents reset when the server restarts.</p>}
        </div>
      )}

      <section className={`intro ${empty ? '' : 'compact'}`}>
        <h1>{docs.length ? 'Ask your paperwork.' : 'Start a folder.'}</h1>
        <form
          className="askbox"
          onSubmit={(e) => {
            e.preventDefault()
            ask(input)
          }}
        >
          <label htmlFor="q">
            {docs.length
              ? `${docs.length} ${docs.length === 1 ? 'document' : 'documents'} in your folder. What do you want to know?`
              : 'Add a document below, or drop one anywhere on the page.'}
          </label>
          <div className="askrow">
            <input
              id="q"
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={docs.length ? 'Am I covered if my laptop is stolen?' : 'Upload a document first'}
              disabled={!docs.length}
              autoComplete="off"
            />
            <button className="btn" disabled={busy || !input.trim()}>
              Ask
            </button>
          </div>
          {empty && docs.length > 0 && (
            <div className="chips">
              {SUGGESTIONS.map((s) => (
                <button key={s} type="button" onClick={() => ask(s)}>
                  {s}
                </button>
              ))}
            </div>
          )}
        </form>
      </section>

      <Tray docs={docs} selected={selected} setSelected={setSelected} cited={cited} onUploaded={refresh} onDelete={remove} />

      {!empty && (
        <section className="thread" aria-live="polite">
          {messages.map((m, i) => (
            <Turn
              key={i}
              msg={m}
              onSettings={() => setShowKey(true)}
              onCite={(msg, n) => msg.sources?.[n - 1] && setOpen({ source: msg.sources[n - 1], question: msg.question })}
            />
          ))}
          {busy && <Reading />}
          <div ref={endRef} />
        </section>
      )}

      <footer className="foot">
        <span>DocSensei answers only from your documents and cites the source.</span>
        <span>Information, not legal, medical or financial advice.</span>
      </footer>

      {open?.source && <SourceSheet source={open.source} question={open.question} onClose={() => setOpen(null)} />}
      {showKey && <KeyDialog me={me} onClose={() => setShowKey(false)} onChange={loadMe} />}
    </div>
  )
}

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()))
  const [docs, setDocs] = useState([])
  const [me, setMe] = useState(null)

  const refresh = useCallback(async () => {
    try {
      setDocs(await api('/documents'))
    } catch {
      setAuthed(Boolean(getToken()))
    }
  }, [])

  const loadMe = useCallback(async () => {
    try {
      setMe(await api('/me'))
    } catch {
      setAuthed(Boolean(getToken()))
    }
  }, [])

  useEffect(() => {
    if (authed) {
      refresh()
      loadMe()
    }
  }, [authed, refresh, loadMe])

  if (!authed) return <Login onDone={() => setAuthed(true)} />

  return (
    <Desk
      me={me}
      docs={docs}
      refresh={refresh}
      loadMe={loadMe}
      onLogout={async () => {
        await api('/auth/logout', { method: 'POST' }).catch(() => {})
        setToken(null)
        setAuthed(false)
        setDocs([])
        setMe(null)
      }}
    />
  )
}
