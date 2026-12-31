"""OCR for scanned PDFs and photos, using Claude's vision with the user's own key.

Why Claude instead of Tesseract: no system packages to install on the server,
it handles phone photos, tables, stamps and handwriting far better, and it
costs the user only a few cents per document.

Claude returns the text with "=== PAGE n ===" markers so chunks keep their page
numbers and citations still say "page 3".
"""
from __future__ import annotations

import base64
import re

from . import llm
from .config import CLAUDE_MODEL

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}

# A PDF page with less extractable text than this is treated as scanned.
MIN_CHARS_PER_PAGE = 40

PROMPT = """Transcribe all of the text in this document exactly as written, page by page.
Start each page with a line "=== PAGE n ===" (n = page number, starting at 1).
Keep headings, list numbering, dollar amounts, dates and table rows (write table cells separated by " | ").
Do not summarize, explain, translate or fix anything. If a part is unreadable, write [illegible].
Output only the transcription."""


def is_image(filename: str) -> bool:
    return any(filename.lower().endswith(ext) for ext in IMAGE_TYPES)


def needs_ocr(pages: list[tuple[int, str]]) -> bool:
    if not pages:
        return True
    total = sum(len(t.strip()) for _, t in pages)
    return total < MIN_CHARS_PER_PAGE * len(pages)


def _block(filename: str, data: bytes) -> dict:
    b64 = base64.standard_b64encode(data).decode()
    name = filename.lower()
    if name.endswith(".pdf"):
        return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
    media = next(m for ext, m in IMAGE_TYPES.items() if name.endswith(ext))
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}}


def parse_pages(text: str) -> list[tuple[int, str]]:
    parts = re.split(r"^=== PAGE (\d+) ===\s*$", text, flags=re.MULTILINE)
    if len(parts) < 3:  # no markers: treat it all as page 1
        return [(1, text.strip())]
    pages = []
    for i in range(1, len(parts) - 1, 2):
        pages.append((int(parts[i]), parts[i + 1].strip()))
    return pages


def transcribe(filename: str, data: bytes, api_key: str | None) -> list[tuple[int, str]]:
    """Return [(page, text)] read by Claude. Raises llm.NoApiKey without a key."""
    client = llm.client(api_key)
    # Streaming: a long scanned document can produce a lot of text.
    with client.beta.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=64000,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": [_block(filename, data), {"type": "text", "text": PROMPT}]}],
    ) as stream:
        message = stream.get_final_message()
    if message.stop_reason == "refusal":
        raise ValueError("Claude couldn't read this document.")
    text = "".join(b.text for b in message.content if b.type == "text")
    return parse_pages(text)
