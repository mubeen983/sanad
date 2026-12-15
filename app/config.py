"""Central configuration. Values come from environment variables / .env."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
CHROMA_DIR = DATA_DIR / "chroma"
CHATS_DIR = DATA_DIR / "chats"
EVAL_DIR = DATA_DIR / "evals"
REGISTRY_FILE = DATA_DIR / "documents.json"

# A deployment can ship a ready-made library in seed_data/; it is copied in on first start.
SEED_DIR = BASE_DIR / "seed_data"
if SEED_DIR.is_dir() and not REGISTRY_FILE.exists():
    import shutil

    shutil.copytree(SEED_DIR, DATA_DIR, dirs_exist_ok=True)

for _d in (DATA_DIR, UPLOAD_DIR, CHROMA_DIR, CHATS_DIR, EVAL_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Public deployments: optional passcode and per-visitor limits, so a shared link cannot run up the API bill.
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
RATE_LIMIT_QUESTIONS_PER_HOUR = int(os.getenv("RATE_LIMIT_QUESTIONS_PER_HOUR", "0"))  # 0 = unlimited
RATE_LIMIT_UPLOADS_PER_HOUR = int(os.getenv("RATE_LIMIT_UPLOADS_PER_HOUR", "0"))

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "")  # leave empty for api.openai.com

# Backup provider: used automatically when OpenAI is out of quota, rate-limited, or unreachable.
# Ollama cloud (https://ollama.com/v1 with an API key) or a local server (http://localhost:11434/v1, no key).
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY", "")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "https://ollama.com/v1")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")
OLLAMA_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "")  # optional, for OCR while OpenAI is down
FORCE_PROVIDER = os.getenv("FORCE_PROVIDER", "").lower()  # "openai" or "ollama" to disable fallback (testing)
HARD_FAIL_COOLDOWN_S = int(os.getenv("HARD_FAIL_COOLDOWN_S", "900"))  # quota / bad key: retry OpenAI after 15 min
SOFT_FAIL_COOLDOWN_S = int(os.getenv("SOFT_FAIL_COOLDOWN_S", "60"))  # rate limit / outage: retry after 1 min
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-4.1-mini")
UTILITY_MODEL = os.getenv("UTILITY_MODEL", "gpt-4.1-mini")  # query planning, summaries, judging
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
VISION_MODEL = os.getenv("VISION_MODEL", "gpt-4.1-mini")  # OCR for scanned pages / images

# Models a user may pick in the UI
AVAILABLE_MODELS = [
    {"id": "gpt-4.1-mini", "label": "GPT-4.1 mini", "note": "Fast and accurate (default)"},
    {"id": "gpt-4.1", "label": "GPT-4.1", "note": "Highest quality, slower"},
    {"id": "gpt-4o-mini", "label": "GPT-4o mini", "note": "Cheapest"},
    {"id": "gpt-5.4-mini", "label": "GPT-5.4 mini", "note": "Reasoning model"},
]

# Ingestion
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "50"))
MAX_FILES_PER_UPLOAD = 20
CHUNK_TOKENS = int(os.getenv("CHUNK_TOKENS", "300"))
CHUNK_OVERLAP_TOKENS = int(os.getenv("CHUNK_OVERLAP_TOKENS", "60"))
MAX_OCR_PAGES = int(os.getenv("MAX_OCR_PAGES", "40"))
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv", ".html", ".htm", ".png", ".jpg", ".jpeg", ".webp"}

# Retrieval
DEFAULT_TOP_K = int(os.getenv("TOP_K", "6"))
RERANK = os.getenv("RERANK", "true").lower() not in ("0", "false", "no")  # LLM re-ranking of retrieved passages
MAX_QUESTION_CHARS = 2000
RRF_K = 60
