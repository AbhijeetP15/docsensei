"""Settings, read from environment variables so nothing secret lives in code."""
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("DOCSENSEI_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
CHROMA_DIR = DATA_DIR / "chroma"
UPLOAD_DIR = DATA_DIR / "uploads"
SQLITE_PATH = DATA_DIR / "docsensei.db"

# Claude model used to write answers. Embeddings run locally in ChromaDB.
CLAUDE_MODEL = os.getenv("DOCSENSEI_MODEL", "claude-opus-5-5")

# Chunking: ~800 characters with 150 overlap keeps a clause and its context together.
CHUNK_SIZE = int(os.getenv("DOCSENSEI_CHUNK_SIZE", "800"))
CHUNK_OVERLAP = int(os.getenv("DOCSENSEI_CHUNK_OVERLAP", "150"))
TOP_K = int(os.getenv("DOCSENSEI_TOP_K", "6"))

MAX_UPLOAD_MB = int(os.getenv("DOCSENSEI_MAX_UPLOAD_MB", "25"))

for d in (DATA_DIR, CHROMA_DIR, UPLOAD_DIR):
    d.mkdir(parents=True, exist_ok=True)
