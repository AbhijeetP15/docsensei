# DocSensei

Upload your everyday paperwork (insurance policies, leases, medical bills, loans, offer letters, IRS letters) and ask questions about it in plain English. Every answer cites the exact passage and page it came from.

## How it works

```
upload PDF/TXT ─► extract text per page (pypdf) ─► structure-aware chunks (~800 chars, 150 overlap)
              ─► guess doc type ─► ChromaDB (local all-MiniLM-L6-v2 embeddings, cosine) + SQLite record

question ─► hybrid retrieval: ChromaDB vector search + BM25 keyword search, fused with Reciprocal Rank Fusion
         ─► top 6 chunks, filtered to the signed-in user (and optional doc / doc-type filter)
         ─► Claude answers ONLY from those chunks, citing [n] ─► React UI shows clickable citations
```

| Piece | Choice | Why |
|---|---|---|
| API | FastAPI (Python) | Python has the best RAG tooling; FastAPI is small and typed |
| Vector DB | ChromaDB (embedded, persisted to `backend/data/chroma`) | No server to run, embeddings computed locally for free |
| Keyword search | rank-bm25 | Catches exact terms like "$500", "CP2000", "deductible" that embeddings blur |
| LLM | Claude (`claude-opus-5-5`, effort `low`) | Grounded answers with citations; server-side refusal fallback enabled |
| Accounts | SQLite + PBKDF2 password hashes + bearer tokens | Every chunk is tagged with `user_id`, so users never see each other's docs |
| UI | React + Vite | Upload, document list, chat, citation chips that open the source passage |

## Run it

```bash
# backend
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...      # needed for answers; search works without it
uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to :8000
```

The first upload downloads the 80 MB embedding model once (to `~/.cache/chroma`).

## Tests and evaluation

```bash
cd backend
pytest -q                          # 7 API tests, Claude mocked
python -m eval.run_eval            # retrieval eval, free and offline
python -m eval.run_eval --answers  # + answer accuracy graded by Claude (uses API credits)
```

The eval set is `eval/questions.jsonl`: 69 questions over 6 sample documents in `eval/sample_docs/`, each labelled with the document and an evidence string that must appear in a retrieved chunk.

Current retrieval results (k=5, 45 chunks):

| mode | hit@1 | hit@5 | MRR | retrieval p95 |
|---|---|---|---|---|
| vector only | 0.739 | 0.942 | 0.824 | ~170 ms |
| BM25 only | 0.609 | 0.884 | 0.714 | <1 ms |
| **hybrid (RRF)** | **0.812** | **0.957** | **0.870** | ~220 ms |

Hybrid beats vector-only by +9.9% hit@1 and +5.6% MRR on this set.

## API

| Method | Path | Body |
|---|---|---|
| POST | `/api/auth/register`, `/api/auth/login` | `{email, password}` → `{token}` |
| GET | `/api/documents` | |
| POST | `/api/documents` | multipart `file`, optional `doc_type` |
| DELETE | `/api/documents/{id}` | |
| POST | `/api/search` | `{query, mode: vector\|bm25\|hybrid, k, doc_ids?, doc_type?}` |
| POST | `/api/ask` | `{question, mode?, k?, doc_ids?, doc_type?, history?}` → `{answer, sources[], timing_ms}` |

Send `Authorization: Bearer <token>` on everything except auth.

## Roadmap

- Cross-encoder reranking on the fused top 20
- OCR for scanned PDFs and phone photos
- Grow the eval set to 150 questions across more document types
- Per-type extraction (deadlines, costs, exclusions) as structured cards
- Streaming answers
