"""Optional second-stage reranker.

Hybrid retrieval returns a candidate pool (default 20). A cross-encoder then reads
each (question, chunk) pair together and scores relevance, which is more accurate
than comparing two separately computed embeddings. We keep the top k.

Uses fastembed's ONNX cross-encoder (ms-marco-MiniLM-L-6-v2, ~80 MB, CPU only).
The model downloads from Hugging Face on first use. If it can't be loaded, the
app falls back to plain hybrid results and says so in the response.
"""
from __future__ import annotations

import os
import threading
from typing import Protocol

RERANK_MODEL = os.getenv("DOCSENSEI_RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2")


class Scorer(Protocol):
    def rerank(self, query: str, documents: list[str]): ...


_model: Scorer | None = None
_error: str | None = None
_lock = threading.Lock()


def load() -> Scorer | None:
    """Load the cross-encoder once. Returns None if it isn't available."""
    global _model, _error
    with _lock:
        if _model is not None or _error is not None:
            return _model
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            _model = TextCrossEncoder(RERANK_MODEL)
        except Exception as e:  # not installed, or model download blocked
            _error = f"{type(e).__name__}: {e}"
        return _model


def set_model(model: Scorer | None) -> None:
    """Inject a scorer (used by tests)."""
    global _model, _error
    _model, _error = model, None


def last_error() -> str | None:
    return _error


def rerank(query: str, hits: list, k: int) -> list:
    model = load()
    if model is None or not hits:
        return hits[:k]
    scores = list(model.rerank(query, [h.text for h in hits]))
    order = sorted(range(len(hits)), key=lambda i: scores[i], reverse=True)[:k]
    out = []
    for i in order:
        hits[i].score = round(float(scores[i]), 4)
        out.append(hits[i])
    return out
