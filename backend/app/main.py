"""DocSensei API.

POST /api/auth/register, /api/auth/login   -> {token}
GET  /api/documents                         -> your documents
POST /api/documents  (multipart file, optional doc_type)
DELETE /api/documents/{id}
POST /api/search  {query, mode, k, doc_ids?, doc_type?}  -> retrieved chunks only
POST /api/ask     {question, mode?, doc_ids?, doc_type?, history?} -> answer + sources
"""
from __future__ import annotations

import time
import uuid
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import db, llm
from .config import MAX_UPLOAD_MB, TOP_K, UPLOAD_DIR
from .ingest import DOC_TYPES, chunk_pages, extract_pages, guess_doc_type
from .retrieval import Store

app = FastAPI(title="DocSensei", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

db.init()
store = Store()

Mode = Literal["vector", "bm25", "hybrid", "rerank"]


def current_user(authorization: str = Header(default="")) -> int:
    token = authorization.removeprefix("Bearer ").strip()
    user_id = db.user_for_token(token) if token else None
    if user_id is None:
        raise HTTPException(401, "Sign in first.")
    return user_id


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=200)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    mode: Mode = "hybrid"
    k: int = Field(default=TOP_K, ge=1, le=20)
    doc_ids: list[str] | None = None
    doc_type: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    mode: Mode = "hybrid"
    k: int = Field(default=TOP_K, ge=1, le=20)
    doc_ids: list[str] | None = None
    doc_type: str | None = None
    history: list[dict] | None = None


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/auth/register")
def register(body: Credentials):
    try:
        user_id = db.create_user(body.email, body.password)
    except Exception:
        raise HTTPException(409, "That email is already registered.")
    return {"token": db.new_token(user_id)}


@app.post("/api/auth/login")
def login(body: Credentials):
    user_id = db.check_login(body.email, body.password)
    if user_id is None:
        raise HTTPException(401, "Wrong email or password.")
    return {"token": db.new_token(user_id)}


@app.get("/api/doc-types")
def doc_types():
    return sorted([*DOC_TYPES.keys(), "other"])


@app.get("/api/documents")
def documents(user_id: int = Depends(current_user)):
    return db.list_documents(user_id)


@app.post("/api/documents")
async def upload(
    file: UploadFile = File(...),
    doc_type: str | None = Form(default=None),
    user_id: int = Depends(current_user),
):
    data = await file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
    filename = file.filename or "document"
    try:
        pages = extract_pages(filename, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "Couldn't read that file. Is it a valid PDF?")

    chunks = chunk_pages(pages)
    if not chunks:
        raise HTTPException(422, "No text found. Scanned PDFs need OCR, which isn't supported yet.")

    full_text = "\n".join(t for _, t in pages)
    dtype = doc_type if doc_type in [*DOC_TYPES, "other"] else guess_doc_type(full_text)
    doc_id = uuid.uuid4().hex[:12]

    user_dir = UPLOAD_DIR / str(user_id)
    user_dir.mkdir(exist_ok=True)
    (user_dir / f"{doc_id}_{filename.replace('/', '_')}").write_bytes(data)

    store.add(user_id, doc_id, filename, dtype, chunks)
    db.add_document(doc_id, user_id, filename, dtype, len(pages), len(chunks))
    return {"id": doc_id, "filename": filename, "doc_type": dtype, "pages": len(pages), "chunks": len(chunks)}


@app.delete("/api/documents/{doc_id}")
def delete(doc_id: str, user_id: int = Depends(current_user)):
    if not db.delete_document(doc_id, user_id):
        raise HTTPException(404, "Document not found.")
    store.delete_doc(user_id, doc_id)
    for f in (UPLOAD_DIR / str(user_id)).glob(f"{doc_id}_*"):
        f.unlink(missing_ok=True)
    return {"deleted": doc_id}


def _hit_json(h, n: int) -> dict:
    return {"n": n, "doc_id": h.doc_id, "filename": h.filename, "doc_type": h.doc_type, "page": h.page, "text": h.text, "score": h.score}


@app.post("/api/search")
def search(body: SearchRequest, user_id: int = Depends(current_user)):
    t0 = time.perf_counter()
    hits = store.search(user_id, body.query, body.k, body.mode, body.doc_ids, body.doc_type)
    return {"results": [_hit_json(h, i) for i, h in enumerate(hits, 1)], "retrieval_ms": round((time.perf_counter() - t0) * 1000, 1)}


@app.post("/api/ask")
def ask(body: AskRequest, user_id: int = Depends(current_user)):
    t0 = time.perf_counter()
    hits = store.search(user_id, body.question, body.k, body.mode, body.doc_ids, body.doc_type)
    t1 = time.perf_counter()
    try:
        result = llm.answer(body.question, hits, body.history)
    except Exception as e:  # missing key, network, rate limit: still return the sources
        reason = "no API key is set (export ANTHROPIC_API_KEY)" if "authentication" in str(e).lower() else type(e).__name__
        result = {"answer": None, "error": f"Couldn't reach Claude: {reason}. Showing the matching passages instead."}
    t2 = time.perf_counter()
    return {
        **result,
        "sources": [_hit_json(h, i) for i, h in enumerate(hits, 1)],
        "timing_ms": {"retrieval": round((t1 - t0) * 1000, 1), "generation": round((t2 - t1) * 1000, 1)},
    }
