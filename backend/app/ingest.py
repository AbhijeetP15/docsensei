"""Turn an uploaded file into clean text chunks with page numbers.

Chunking is structure-aware: we split on paragraph and section boundaries first
and only fall back to sentence/word splits when a paragraph is too long. Each
chunk keeps the page it came from so answers can cite "p. 4".
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader

from .config import CHUNK_OVERLAP, CHUNK_SIZE

# Keyword rules for guessing a document's type. Cheap, offline, and good enough
# to drive filters; the user can override the type on upload.
DOC_TYPES: dict[str, list[str]] = {
    "insurance": ["policyholder", "deductible", "premium", "coverage", "insured", "exclusion", "endorsement"],
    "lease": ["landlord", "tenant", "lease", "security deposit", "premises", "rent"],
    "medical_bill": ["patient", "cpt", "diagnosis", "amount due", "provider", "explanation of benefits", "copay"],
    "loan": ["borrower", "lender", "apr", "principal", "amortization", "promissory", "loan"],
    "employment": ["employee", "employer", "salary", "non-compete", "at-will", "vesting", "offer"],
    "government": ["internal revenue", "irs", "department of", "notice", "uscis", "dmv", "taxpayer"],
    "warranty": ["warranty", "service call fee", "covered items", "contract holder", "waiting period"],
    "utility_bill": ["statement", "data used", "plan charges", "billing period", "wireless", "kwh", "autopay"],
    "credit_card": ["cardmember", "apr", "cash advance", "balance transfer", "minimum payment", "credit limit"],
}


@dataclass
class Chunk:
    text: str
    page: int
    index: int


def extract_pages(filename: str, data: bytes) -> list[tuple[int, str]]:
    """Return [(page_number, text)] for PDFs, or one page for plain text."""
    name = filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    if name.endswith((".txt", ".md")):
        return [(1, data.decode("utf-8", errors="replace"))]
    raise ValueError("Unsupported file type. Upload a PDF, .txt or .md file.")


def clean(text: str) -> str:
    text = text.replace(" ", " ")
    text = re.sub(r"-\n(\w)", r"\1", text)  # re-join hyphenated line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_long(paragraph: str, size: int) -> list[str]:
    """Split an oversized paragraph on sentence boundaries, then words."""
    sentences = re.split(r"(?<=[.!?;:])\s+", paragraph)
    out, buf = [], ""
    for s in sentences:
        if len(s) > size:  # a single monster sentence: hard-wrap by words
            words, piece = s.split(), ""
            for w in words:
                if len(piece) + len(w) + 1 > size and piece:
                    out.append(piece)
                    piece = ""
                piece = f"{piece} {w}".strip()
            s = piece
        if len(buf) + len(s) + 1 > size and buf:
            out.append(buf)
            buf = ""
        buf = f"{buf} {s}".strip()
    if buf:
        out.append(buf)
    return out


def chunk_pages(pages: list[tuple[int, str]], size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page_no, raw in pages:
        text = clean(raw)
        if not text:
            continue
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-Z0-9][A-Z0-9 .)-]{3,}\n)", text) if p.strip()]
        pieces: list[str] = []
        for p in paragraphs:
            pieces.extend(_split_long(p, size) if len(p) > size else [p])

        buf = ""
        for piece in pieces:
            if len(buf) + len(piece) + 2 > size and buf:
                chunks.append(Chunk(buf, page_no, len(chunks)))
                tail = buf[-overlap:] if overlap else ""
                # start the overlap on a word boundary
                tail = tail[tail.find(" ") + 1:] if " " in tail else tail
                buf = tail
            buf = f"{buf}\n\n{piece}".strip()
        if buf:
            chunks.append(Chunk(buf, page_no, len(chunks)))
    return chunks


def guess_doc_type(text: str) -> str:
    lower = text.lower()
    scores = {t: sum(lower.count(k) for k in kws) for t, kws in DOC_TYPES.items()}
    best, score = max(scores.items(), key=lambda kv: kv[1])
    return best if score >= 3 else "other"
