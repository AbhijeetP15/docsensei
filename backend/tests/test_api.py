"""End-to-end API tests. Claude is mocked, so these run without an API key."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["DOCSENSEI_DATA_DIR"] = tempfile.mkdtemp(prefix="docsensei-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import llm, main, ocr  # noqa: E402
from app.ingest import chunk_pages, guess_doc_type  # noqa: E402

SAMPLES = Path(__file__).resolve().parent.parent / "eval" / "sample_docs"
client = TestClient(main.app)


def auth(email: str) -> dict:
    r = client.post("/api/auth/register", json={"email": email, "password": "secret123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(autouse=True)
def fake_claude(monkeypatch):
    def fake_answer(question, hits, history=None, api_key=None):
        return {"answer": f"Answer citing [1] from {hits[0].filename}" if hits else "nothing", "refused": False}
    monkeypatch.setattr(llm, "answer", fake_answer)


def upload(headers, name):
    with open(SAMPLES / name, "rb") as f:
        return client.post("/api/documents", headers=headers, files={"file": (name, f, "text/plain")})


def test_requires_auth():
    assert client.get("/api/documents").status_code == 401


def test_login_and_wrong_password():
    auth("login@example.com")
    assert client.post("/api/auth/login", json={"email": "login@example.com", "password": "secret123"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "login@example.com", "password": "nope12345"}).status_code == 401


def test_upload_ask_delete_flow():
    h = auth("flow@example.com")
    r = upload(h, "renters_insurance_policy.txt")
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["doc_type"] == "insurance" and doc["chunks"] > 3

    assert upload(h, "apartment_lease.txt").json()["doc_type"] == "lease"
    assert len(client.get("/api/documents", headers=h).json()) == 2

    r = client.post("/api/ask", headers=h, json={"question": "Is flood damage covered?"})
    body = r.json()
    assert r.status_code == 200
    assert body["sources"][0]["filename"] == "renters_insurance_policy.txt"
    assert any("Flood" in s["text"] for s in body["sources"])
    assert "[1]" in body["answer"]

    # filter by document type
    r = client.post("/api/search", headers=h, json={"query": "deposit", "doc_type": "lease"})
    assert {s["doc_type"] for s in r.json()["results"]} == {"lease"}

    assert client.delete(f"/api/documents/{doc['id']}", headers=h).status_code == 200
    r = client.post("/api/search", headers=h, json={"query": "flood", "doc_ids": [doc["id"]]})
    assert r.json()["results"] == []


def test_users_are_isolated():
    a, b = auth("a@example.com"), auth("b@example.com")
    upload(a, "medical_bill_eob.txt")
    r = client.post("/api/search", headers=b, json={"query": "hospital bill amount due"})
    assert r.json()["results"] == []


def test_rejects_unsupported_file():
    h = auth("bad@example.com")
    r = client.post("/api/documents", headers=h, files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 400


def test_chunking_keeps_pages_and_size():
    chunks = chunk_pages([(1, "Para one. " * 50), (2, "Second page text.")], size=200, overlap=40)
    assert {c.page for c in chunks} == {1, 2}
    assert all(len(c.text) <= 260 for c in chunks)


def test_doc_type_guess():
    assert guess_doc_type((SAMPLES / "irs_notice.txt").read_text()) == "government"
    assert guess_doc_type((SAMPLES / "auto_loan_agreement.txt").read_text()) == "loan"
    assert guess_doc_type((SAMPLES / "job_offer_letter.txt").read_text()) == "employment"


def test_rerank_mode_reorders_with_cross_encoder():
    from app import rerank

    class FakeCrossEncoder:  # scores a chunk higher the more it mentions "flood"
        def rerank(self, query, documents):
            return [d.lower().count("flood") for d in documents]

    rerank.set_model(FakeCrossEncoder())
    try:
        h = auth("rerank@example.com")
        upload(h, "renters_insurance_policy.txt")
        upload(h, "auto_insurance_policy.txt")
        r = client.post("/api/search", headers=h, json={"query": "is flood covered", "mode": "rerank", "k": 3})
        results = r.json()["results"]
        assert r.status_code == 200 and len(results) == 3
        counts = [s["text"].lower().count("flood") for s in results]
        assert counts == sorted(counts, reverse=True) and counts[0] > 0
    finally:
        rerank.set_model(None)


def test_api_key_saved_encrypted_and_used(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "check_key", lambda key: None)
    monkeypatch.setattr(llm, "answer", lambda q, hits, history=None, api_key=None: seen.setdefault("key", api_key) and {"answer": "ok [1]", "refused": False})
    h = auth("key@example.com")
    assert client.get("/api/me", headers=h).json()["has_api_key"] is False

    key = "sk-ant-api03-" + "x" * 40 + "WXYZ"
    r = client.put("/api/me/api-key", headers=h, json={"api_key": key})
    assert r.status_code == 200 and r.json()["api_key_hint"].endswith("WXYZ")

    from app import db
    stored = db.get_user(db.user_for_token(h["Authorization"].split()[1]))["api_key_enc"]
    assert key not in stored  # encrypted at rest

    upload(h, "phone_bill.txt")
    client.post("/api/ask", headers=h, json={"question": "How much is my phone bill?"})
    assert seen["key"] == key  # the user's own key reaches Claude

    assert client.delete("/api/me/api-key", headers=h).json()["has_api_key"] is False


def test_ask_without_key_returns_sources_and_flag(monkeypatch):
    def no_key(*a, **k):
        raise llm.NoApiKey()
    monkeypatch.setattr(llm, "answer", no_key)
    h = auth("nokey@example.com")
    upload(h, "irs_notice.txt")
    body = client.post("/api/ask", headers=h, json={"question": "How much do I owe the IRS?"}).json()
    assert body["needs_api_key"] is True and body["sources"]


def test_photo_upload_uses_ocr(monkeypatch):
    calls = {}

    def fake_transcribe(filename, data, api_key):
        calls["file"] = filename
        return [(1, "SHIELDPLUS RECEIPT\n\nService call fee: $100 per claim. Roof leaks are not covered.")]

    monkeypatch.setattr(ocr, "transcribe", fake_transcribe)
    h = auth("photo@example.com")
    r = client.post("/api/documents", headers=h, files={"file": ("receipt.jpg", b"\xff\xd8fakejpeg", "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["ocr"] is True and calls["file"] == "receipt.jpg"
    hits = client.post("/api/search", headers=h, json={"query": "roof leak"}).json()["results"]
    assert hits and "Roof leaks" in hits[0]["text"]


def test_scan_without_key_asks_for_key():
    h = auth("scan@example.com")
    r = client.post("/api/documents", headers=h, files={"file": ("scan.png", b"\x89PNGfake", "image/png")})
    assert r.status_code == 422 and "API key" in r.json()["detail"]


def test_ocr_page_parsing():
    pages = ocr.parse_pages("=== PAGE 1 ===\nHello\n=== PAGE 2 ===\nWorld")
    assert pages == [(1, "Hello"), (2, "World")]
    assert ocr.needs_ocr([(1, ""), (2, "  ")]) and not ocr.needs_ocr([(1, "x" * 500)])


def test_demo_flag(monkeypatch):
    monkeypatch.setenv("DOCSENSEI_DEMO", "1")
    assert client.get("/api/config").json() == {"demo": True}
    monkeypatch.setenv("DOCSENSEI_DEMO", "0")
    assert client.get("/api/config").json() == {"demo": False}
