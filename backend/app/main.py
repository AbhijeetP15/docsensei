"""DocSensei API.

POST   /api/auth/register, /api/auth/login   -> {token}
POST   /api/auth/logout
GET    /api/me                               -> {email, has_api_key, api_key_hint}
PUT    /api/me/api-key   {api_key}           -> checks the key with Anthropic, stores it encrypted
DELETE /api/me/api-key
GET    /api/documents                        -> your documents
POST   /api/documents    (multipart file, optional doc_type)   PDF, TXT, MD, or a photo (OCR)
DELETE /api/documents/{id}
POST   /api/search  {query, mode, k, doc_ids?, doc_type?}  -> retrieved chunks only
POST   /api/ask     {question, mode?, doc_ids?, doc_type?, history?} -> answer + sources

If frontend/dist exists (production build), the React app is served from "/".
"""
from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Literal

import anthropic
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, llm, ocr, secrets_box
from .config import MAX_UPLOAD_MB, TOP_K, UPLOAD_DIR
from .ingest import DOC_TYPES, chunk_pages, extract_pages, guess_doc_type
from .retrieval import Store

app = FastAPI(title="DocSensei", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

db.init()
store = Store()

Mode = Literal["vector", "bm25", "hybrid", "rerank"]
NO_KEY = "Add your Claude API key in Settings first."


def _token(authorization: str) -> str:
    return authorization.removeprefix("Bearer ").strip()


def current_user(authorization: str = Header(default="")) -> int:
    token = _token(authorization)
    user_id = db.user_for_token(token) if token else None
    if user_id is None:
        raise HTTPException(401, "Sign in first.")
    return user_id


def user_api_key(user_id: int) -> str | None:
    enc = db.get_user(user_id).get("api_key_enc")
    return secrets_box.decrypt(enc) if enc else None


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)


class ApiKeyBody(BaseModel):
    api_key: str = Field(min_length=20, max_length=300)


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


@app.get("/api/config")
def config():
    # DOCSENSEI_DEMO=1 on hosts without a persistent disk (e.g. Render free plan)
    return {"demo": os.getenv("DOCSENSEI_DEMO", "") not in ("", "0", "false")}


# ---------- accounts ----------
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


@app.post("/api/auth/logout")
def logout(authorization: str = Header(default="")):
    db.delete_token(_token(authorization))
    return {"ok": True}


@app.get("/api/me")
def me(user_id: int = Depends(current_user)):
    u = db.get_user(user_id)
    return {"email": u["email"], "has_api_key": bool(u["api_key_enc"]), "api_key_hint": u["api_key_hint"]}


@app.put("/api/me/api-key")
def save_api_key(body: ApiKeyBody, user_id: int = Depends(current_user)):
    key = body.api_key.strip()
    try:
        llm.check_key(key)
    except anthropic.AuthenticationError:
        raise HTTPException(400, "Anthropic rejected that key. Check it and try again.")
    except anthropic.PermissionDeniedError:
        raise HTTPException(400, "That key doesn't have access to the Claude API.")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Couldn't reach Anthropic to check the key. Try again in a moment.")
    except anthropic.APIStatusError as e:
        if e.status_code != 404:  # 404 = model lookup not allowed, but the key itself is valid
            raise HTTPException(400, f"Couldn't verify the key ({e.status_code}).")
    db.set_api_key(user_id, secrets_box.encrypt(key), secrets_box.hint(key))
    return {"has_api_key": True, "api_key_hint": secrets_box.hint(key)}


@app.delete("/api/me/api-key")
def delete_api_key(user_id: int = Depends(current_user)):
    db.set_api_key(user_id, None, None)
    return {"has_api_key": False}


# ---------- documents ----------
@app.get("/api/doc-types")
def doc_types():
    return sorted([*DOC_TYPES.keys(), "other"])


@app.get("/api/documents")
def documents(user_id: int = Depends(current_user)):
    return db.list_documents(user_id)


def _read_pages(filename: str, data: bytes, user_id: int) -> tuple[list[tuple[int, str]], bool]:
    """Extract text; fall back to Claude OCR for photos and scanned PDFs."""
    if ocr.is_image(filename):
        pages, used_ocr = [], True
    else:
        try:
            pages = extract_pages(filename, data)
        except ValueError as e:
            raise HTTPException(400, f"{e} Photos (PNG, JPG, WEBP) work too.")
        except Exception:
            raise HTTPException(400, "Couldn't read that file. Is it a valid PDF?")
        used_ocr = filename.lower().endswith(".pdf") and ocr.needs_ocr(pages)
    if used_ocr:
        try:
            pages = ocr.transcribe(filename, data, user_api_key(user_id))
        except llm.NoApiKey:
            raise HTTPException(422, "This looks like a scan or photo. Add your Claude API key in Settings so DocSensei can read it.")
        except anthropic.AuthenticationError:
            raise HTTPException(400, "Your saved Claude API key was rejected. Update it in Settings.")
        except anthropic.APIError as e:
            raise HTTPException(502, f"Claude couldn't read this scan ({type(e).__name__}). Try again.")
    return pages, used_ocr


@app.post("/api/documents")
async def upload(
    file: UploadFile = File(...),
    doc_type: str | None = Form(default=None),
    user_id: int = Depends(current_user),
):
    data = await file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
    filename = Path(file.filename or "document").name

    pages, used_ocr = _read_pages(filename, data, user_id)
    chunks = chunk_pages(pages)
    if not chunks:
        raise HTTPException(422, "No text found in that file.")

    full_text = "\n".join(t for _, t in pages)
    dtype = doc_type if doc_type in [*DOC_TYPES, "other"] else guess_doc_type(full_text)
    doc_id = uuid.uuid4().hex[:12]

    user_dir = UPLOAD_DIR / str(user_id)
    user_dir.mkdir(exist_ok=True)
    (user_dir / f"{doc_id}_{filename}").write_bytes(data)

    store.add(user_id, doc_id, filename, dtype, chunks)
    db.add_document(doc_id, user_id, filename, dtype, len(pages), len(chunks), used_ocr)
    return {"id": doc_id, "filename": filename, "doc_type": dtype, "pages": len(pages), "chunks": len(chunks), "ocr": used_ocr}


@app.delete("/api/documents/{doc_id}")
def delete(doc_id: str, user_id: int = Depends(current_user)):
    if not db.delete_document(doc_id, user_id):
        raise HTTPException(404, "Document not found.")
    store.delete_doc(user_id, doc_id)
    for f in (UPLOAD_DIR / str(user_id)).glob(f"{doc_id}_*"):
        f.unlink(missing_ok=True)
    return {"deleted": doc_id}


# ---------- questions ----------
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
        result = llm.answer(body.question, hits, body.history, api_key=user_api_key(user_id))
    except llm.NoApiKey:
        result = {"answer": None, "error": f"{NO_KEY} Here are the matching passages meanwhile.", "needs_api_key": True}
    except anthropic.AuthenticationError:
        result = {"answer": None, "error": "Your saved Claude API key was rejected. Update it in Settings.", "needs_api_key": True}
    except anthropic.RateLimitError:
        result = {"answer": None, "error": "Your Claude API key hit its rate limit or credit limit. Try again shortly."}
    except anthropic.APIError as e:
        result = {"answer": None, "error": f"Couldn't reach Claude ({type(e).__name__}). Showing the matching passages instead."}
    t2 = time.perf_counter()
    return {
        **result,
        "sources": [_hit_json(h, i) for i, h in enumerate(hits, 1)],
        "timing_ms": {"retrieval": round((t1 - t0) * 1000, 1), "generation": round((t2 - t1) * 1000, 1)},
    }


# ---------- web app ----------
DIST = Path(os.getenv("DOCSENSEI_FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found.")
        file = (DIST / path).resolve()
        if path and file.is_file() and DIST.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
