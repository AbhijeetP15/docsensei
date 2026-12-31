"""Answer generation with Claude, grounded in retrieved chunks.

Claude only sees the retrieved excerpts, numbered [1]..[n], and must cite them.
If the excerpts don't contain the answer it says so instead of guessing.
"""
from __future__ import annotations

import os

import anthropic

from .config import CLAUDE_MODEL
from .retrieval import Hit

SYSTEM = """You are DocSensei, an assistant that explains a person's own documents \
(insurance policies, leases, medical bills, loans, employment contracts, government letters) in plain English.

Rules:
- Answer ONLY from the numbered excerpts provided. Do not use outside knowledge about what such documents usually say.
- Cite every factual claim with the excerpt number in square brackets, like [2]. Use several if needed, like [1][3].
- If the excerpts don't answer the question, say "I couldn't find that in your documents." and suggest what document might contain it.
- Lead with the direct answer (a number, date, yes/no) in the first sentence, then explain briefly.
- Point out deadlines, costs, and exclusions that matter to the question.
- Keep it under 180 words unless the person asks for detail. This is information, not legal, medical or financial advice."""

class NoApiKey(Exception):
    """The user hasn't saved a Claude API key yet."""


def client(api_key: str | None = None) -> anthropic.Anthropic:
    """A client for this user's own key. Without one, fall back to the server's
    ANTHROPIC_API_KEY if the operator set one (used by the eval script)."""
    if api_key:
        return anthropic.Anthropic(api_key=api_key)
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return anthropic.Anthropic()
    raise NoApiKey()


def check_key(api_key: str) -> None:
    """Raise if Anthropic rejects the key. Looking up a model is free."""
    client(api_key).models.retrieve(CLAUDE_MODEL)


def format_context(hits: list[Hit]) -> str:
    return "\n\n".join(
        f"[{i}] (from \"{h.filename}\", {h.doc_type}, page {h.page})\n{h.text}" for i, h in enumerate(hits, 1)
    )


def answer(question: str, hits: list[Hit], history: list[dict] | None = None, api_key: str | None = None) -> dict:
    if not hits:
        return {"answer": "I couldn't find anything in your documents yet. Upload a document first.", "refused": False}

    user_turn = f"Excerpts from my documents:\n\n{format_context(hits)}\n\nQuestion: {question}"
    messages = [*(history or [])[-6:], {"role": "user", "content": user_turn}]

    response = client(api_key).beta.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=4000,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": "low"},  # short grounded Q&A: low effort keeps latency down
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines, the API retries on a fallback model
    )
    if response.stop_reason == "refusal":
        return {"answer": "I can't help with that question.", "refused": True}
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return {
        "answer": text,
        "refused": False,
        "usage": {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens},
    }
