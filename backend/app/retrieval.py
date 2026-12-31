"""Vector store (ChromaDB) plus hybrid retrieval.

Three retrieval modes, so the eval can compare them:
  - "vector": ChromaDB cosine similarity on local MiniLM embeddings
  - "bm25":   keyword ranking (good at exact terms like "deductible" or "$500")
  - "hybrid": both lists fused with Reciprocal Rank Fusion (the default)
  - "rerank": hybrid top 20, re-scored by a cross-encoder (see rerank.py)

Every query is filtered by user_id, so one user never sees another's chunks.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

import chromadb
from rank_bm25 import BM25Okapi

from .config import CHROMA_DIR
from .ingest import Chunk

COLLECTION = "docsensei-chunks"
RRF_K = 60  # standard constant from the RRF paper

_STOP = set(
    "a an and are as at be by can do does for from has have how i if in is it its my of on or "
    "that the this to was what when where which who will with you your am me".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9$%.]+", text.lower()) if t not in _STOP]


@dataclass
class Hit:
    id: str
    text: str
    doc_id: str
    filename: str
    doc_type: str
    page: int
    score: float


class Store:
    def __init__(self, path: str | None = None, ephemeral: bool = False):
        self.client = chromadb.EphemeralClient() if ephemeral else chromadb.PersistentClient(path=str(path or CHROMA_DIR))
        self.col = self.client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
        self._bm25: dict[str, tuple[BM25Okapi, list[str], list[str], list[dict]]] = {}
        self._lock = threading.Lock()

    # ---------- writes ----------
    def add(self, user_id: int, doc_id: str, filename: str, doc_type: str, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        self.col.add(
            ids=[f"{doc_id}:{c.index}" for c in chunks],
            documents=[c.text for c in chunks],
            metadatas=[
                {"user_id": str(user_id), "doc_id": doc_id, "filename": filename, "doc_type": doc_type, "page": c.page}
                for c in chunks
            ],
        )
        self._invalidate(user_id)

    def delete_doc(self, user_id: int, doc_id: str) -> None:
        self.col.delete(where={"$and": [{"user_id": str(user_id)}, {"doc_id": doc_id}]})
        self._invalidate(user_id)

    def _invalidate(self, user_id: int) -> None:
        with self._lock:
            self._bm25.pop(str(user_id), None)

    # ---------- reads ----------
    @staticmethod
    def _where(user_id: int, doc_ids: list[str] | None, doc_type: str | None) -> dict:
        clauses: list[dict] = [{"user_id": str(user_id)}]
        if doc_ids:
            clauses.append({"doc_id": {"$in": doc_ids}})
        if doc_type:
            clauses.append({"doc_type": doc_type})
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    def vector(self, user_id: int, query: str, k: int, doc_ids=None, doc_type=None) -> list[Hit]:
        res = self.col.query(query_texts=[query], n_results=k, where=self._where(user_id, doc_ids, doc_type))
        hits = []
        for id_, text, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
            hits.append(Hit(id_, text, meta["doc_id"], meta["filename"], meta["doc_type"], int(meta["page"]), 1 - dist))
        return hits

    def _bm25_index(self, user_id: int):
        key = str(user_id)
        with self._lock:
            if key in self._bm25:
                return self._bm25[key]
        got = self.col.get(where={"user_id": key})
        ids, docs, metas = got["ids"], got["documents"], got["metadatas"]
        index = (BM25Okapi([tokenize(d) for d in docs]) if docs else None, ids, docs, metas)
        with self._lock:
            self._bm25[key] = index
        return index

    def bm25(self, user_id: int, query: str, k: int, doc_ids=None, doc_type=None) -> list[Hit]:
        index, ids, docs, metas = self._bm25_index(user_id)
        if index is None:
            return []
        scores = index.get_scores(tokenize(query))
        ranked = sorted(range(len(ids)), key=lambda i: scores[i], reverse=True)
        hits = []
        for i in ranked:
            m = metas[i]
            if doc_ids and m["doc_id"] not in doc_ids:
                continue
            if doc_type and m["doc_type"] != doc_type:
                continue
            if scores[i] <= 0:
                break
            hits.append(Hit(ids[i], docs[i], m["doc_id"], m["filename"], m["doc_type"], int(m["page"]), float(scores[i])))
            if len(hits) >= k:
                break
        return hits

    def hybrid(self, user_id: int, query: str, k: int, doc_ids=None, doc_type=None) -> list[Hit]:
        pool = max(k * 4, 20)
        lists = [self.vector(user_id, query, pool, doc_ids, doc_type), self.bm25(user_id, query, pool, doc_ids, doc_type)]
        fused: dict[str, float] = {}
        by_id: dict[str, Hit] = {}
        for hits in lists:
            for rank, h in enumerate(hits):
                fused[h.id] = fused.get(h.id, 0.0) + 1.0 / (RRF_K + rank + 1)
                by_id.setdefault(h.id, h)
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        out = []
        for id_ in top:
            h = by_id[id_]
            h.score = round(fused[id_], 5)
            out.append(h)
        return out

    def search(self, user_id: int, query: str, k: int, mode: str = "hybrid", doc_ids=None, doc_type=None) -> list[Hit]:
        if mode == "rerank":  # hybrid candidate pool, then cross-encoder picks the top k
            from . import rerank

            return rerank.rerank(query, self.hybrid(user_id, query, max(k * 4, 20), doc_ids, doc_type), k)
        fn = {"vector": self.vector, "bm25": self.bm25, "hybrid": self.hybrid}[mode]
        return fn(user_id, query, k, doc_ids, doc_type)
