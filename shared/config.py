"""Central configuration. Everything comes from environment variables (see .env.example)."""
from __future__ import annotations
import os
from pathlib import Path

try:  # optional: load .env if python-dotenv is installed
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "processed" / "garment_ops.db"))
DOCS_DIR = Path(os.getenv("DOCS_DIR", DATA_DIR / "documents"))
LOG_DIR = Path(os.getenv("LOG_DIR", ROOT / "logs"))
AUDIT_LOG = Path(os.getenv("AUDIT_LOG", LOG_DIR / "audit.jsonl"))

# The factory is fictional and the data is synthetic, so "today" is fixed for reproducibility.
AS_OF_DATE = os.getenv("AS_OF_DATE", "2026-11-20")
RANDOM_SEED = int(os.getenv("RANDOM_SEED", "42"))

# --- security ---
AUTH_SECRET = os.getenv("AUTH_SECRET", "dev-only-change-me")
MAX_INPUT_CHARS = int(os.getenv("MAX_INPUT_CHARS", "1000"))
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "30"))

# --- RAG ---
# QDRANT_URL empty -> embedded local mode (QDRANT_PATH); set URL + API key for Qdrant Cloud.
QDRANT_URL = os.getenv("QDRANT_URL", "")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "")
QDRANT_PATH = os.getenv("QDRANT_PATH", str(DATA_DIR / "processed" / "qdrant_local"))
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "garment_ops_docs")
# "hashing" = offline deterministic embedder (tests, no downloads)
# "sentence-transformers" = real model named by EMBEDDING_MODEL
EMBEDDING_BACKEND = os.getenv("EMBEDDING_BACKEND", "hashing")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "384"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "4"))
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.15"))

# --- LLM (optional; the system also runs in deterministic 'offline' mode) ---
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "offline")   # offline | openai | anthropic | ollama
LLM_MODEL = os.getenv("LLM_MODEL", "")
