"""DocSensei evaluation harness.

Retrieval eval (free, offline, no API key):
    python -m eval.run_eval
Answer eval (calls Claude to answer, then Claude grades each answer against the gold answer):
    python -m eval.run_eval --answers

For each question we know which document holds the answer and a short evidence
string that must appear in a retrieved chunk. Metrics per retrieval mode:
  hit@1, hit@k   share of questions whose evidence is in the top 1 / top k chunks
  MRR            mean reciprocal rank of the first chunk containing the evidence
  doc_prec@k     share of top-k chunks that come from the right document
  p50/p95 ms     retrieval latency
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from app.ingest import chunk_pages, extract_pages, guess_doc_type  # noqa: E402
from app.retrieval import Store  # noqa: E402

USER = 1
MODES = ["vector", "bm25", "hybrid", "rerank"]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def load_store() -> tuple[Store, dict[str, str]]:
    store = Store(ephemeral=True)
    doc_ids = {}
    for path in sorted((ROOT / "sample_docs").iterdir()):
        pages = extract_pages(path.name, path.read_bytes())
        chunks = chunk_pages(pages)
        doc_id = path.stem
        store.add(USER, doc_id, path.name, guess_doc_type(" ".join(t for _, t in pages)), chunks)
        doc_ids[path.name] = doc_id
    return store, doc_ids


def pct(values: list[float], p: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def retrieval_eval(store: Store, questions: list[dict], k: int) -> dict:
    from app import rerank

    report = {}
    for mode in MODES:
        if mode == "rerank" and rerank.load() is None:
            print(f"Skipping rerank: cross-encoder unavailable ({(rerank.last_error() or '')[:120]})\n")
            continue
        store.search(USER, "warm up", k, mode)  # load the embedding model before timing
        hit1 = hitk = rr = prec = 0.0
        lat = []
        misses = []
        for q in questions:
            t0 = time.perf_counter()
            hits = store.search(USER, q["q"], k, mode)
            lat.append((time.perf_counter() - t0) * 1000)
            ev = norm(q["evidence"])
            rank = next((i for i, h in enumerate(hits, 1) if ev in norm(h.text)), None)
            if rank == 1:
                hit1 += 1
            if rank:
                hitk += 1
                rr += 1 / rank
            else:
                misses.append(q["q"])
            prec += sum(h.filename == q["doc"] for h in hits) / max(len(hits), 1)
        n = len(questions)
        report[mode] = {
            "hit@1": round(hit1 / n, 3),
            f"hit@{k}": round(hitk / n, 3),
            "MRR": round(rr / n, 3),
            f"doc_prec@{k}": round(prec / n, 3),
            "p50_ms": round(statistics.median(lat), 1),
            "p95_ms": round(pct(lat, 95), 1),
            "misses": misses,
        }
    return report


JUDGE = """You are grading a document Q&A system. Compare the system's answer to the gold answer.
Reply with exactly one word: CORRECT if the system's answer states the same key facts as the gold answer \
(extra correct detail is fine), or INCORRECT if it is wrong, missing the key fact, or says it couldn't find it."""


def answer_eval(store: Store, questions: list[dict], k: int, mode: str) -> dict:
    from app import llm

    correct = 0
    lat, rows = [], []
    for q in questions:
        t0 = time.perf_counter()
        hits = store.search(USER, q["q"], k, mode)
        out = llm.answer(q["q"], hits)
        lat.append((time.perf_counter() - t0) * 1000)
        grade = llm.client().messages.create(
            model=llm.CLAUDE_MODEL,
            max_tokens=2000,
            system=JUDGE,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": f"Question: {q['q']}\nGold answer: {q['answer']}\nSystem answer: {out['answer']}"}],
        )
        verdict = "".join(b.text for b in grade.content if b.type == "text").strip().upper()
        ok = verdict.startswith("CORRECT")
        correct += ok
        rows.append({"q": q["q"], "ok": ok, "answer": out["answer"]})
        print(f"{'✓' if ok else '✗'} {q['q']}", flush=True)
    return {
        "mode": mode,
        "accuracy": round(correct / len(questions), 3),
        "e2e_p50_ms": round(statistics.median(lat), 1),
        "e2e_p95_ms": round(pct(lat, 95), 1),
        "wrong": [r for r in rows if not r["ok"]],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--answers", action="store_true", help="also run Claude answer accuracy (uses API credits)")
    ap.add_argument("--mode", default="hybrid", choices=MODES, help="retrieval mode for --answers")
    ap.add_argument("--out", default=str(ROOT / "results.json"))
    args = ap.parse_args()

    questions = [json.loads(line) for line in (ROOT / "questions.jsonl").read_text().splitlines() if line.strip()]
    store, _ = load_store()
    print(f"{len(questions)} questions, {store.col.count()} chunks, k={args.k}\n")

    report = {"retrieval": retrieval_eval(store, questions, args.k)}
    header = f"{'mode':8} {'hit@1':>6} {'hit@'+str(args.k):>6} {'MRR':>6} {'docP@'+str(args.k):>7} {'p50ms':>7} {'p95ms':>7}"
    print(header)
    for mode, r in report["retrieval"].items():
        vals = list(r.values())
        print(f"{mode:8} {vals[0]:6.3f} {vals[1]:6.3f} {vals[2]:6.3f} {vals[3]:7.3f} {vals[4]:7.1f} {vals[5]:7.1f}")
    v = report["retrieval"]["vector"]
    for name in ("hybrid", "rerank"):
        h = report["retrieval"].get(name)
        if h and v["MRR"]:
            print(f"{name} vs vector: MRR {100 * (h['MRR'] - v['MRR']) / v['MRR']:+.1f}%, "
                  f"hit@1 {100 * (h['hit@1'] - v['hit@1']) / max(v['hit@1'], 1e-9):+.1f}%")

    if args.answers:
        print("\nAnswer accuracy:")
        report["answers"] = answer_eval(store, questions, args.k, args.mode)
        a = report["answers"]
        print(f"\naccuracy {a['accuracy']:.1%}  e2e p50 {a['e2e_p50_ms']} ms  p95 {a['e2e_p95_ms']} ms")

    Path(args.out).write_text(json.dumps(report, indent=2))
    print(f"\nSaved {args.out}")


if __name__ == "__main__":
    main()
