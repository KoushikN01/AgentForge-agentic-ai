"""
Central configuration for AgentForge.

Every setting the app needs comes from environment variables, loaded here
in one place. Nothing else in the codebase should call os.environ directly.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load variables from a local .env file (if one exists) into the process
# environment. Existing process variables win; dotenv does not override them.
# Prefer the repo-root .env (works when uvicorn is started from backend/),
# then also allow a cwd .env for local overrides.
_REPO_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_REPO_ROOT / ".env")
load_dotenv()

DEFAULT_BASE_URL = "https://api.tokenlab.amd.com/v1"
# Card title in the AMD Token Lab dashboard is DeepSeek-V4-Flash-0731.
# AMD's published model catalog says the API id is DeepSeek-V4-Flash
# (the card title is not accepted as the model id). Override with AMD_MODEL
# after GET /v1/models if your account catalog differs.
DEFAULT_AMD_MODEL = "DeepSeek-V4-Flash"
DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"


def _optional(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


@dataclass(frozen=True)
class Settings:
    """Typed, read-only view of the app's configuration."""

    openai_api_key: str | None
    openai_base_url: str
    amd_model: str
    embedding_model: str
    request_timeout_seconds: float
    log_level: str
    database_url: str
    rag_mode: str  # "vector" (agentic RAG) or "keyword" (no LLM)


def load_settings() -> Settings:
    """
    Read configuration from environment variables.

    A missing API key is only a problem when something actually constructs
    the AMD client. Importing this module, and the rest of the unit tests,
    does not require a key.
    """
    timeout_raw = os.environ.get("AMD_REQUEST_TIMEOUT_SECONDS", "60")
    try:
        timeout = float(timeout_raw)
    except ValueError:
        timeout = 60.0

    return Settings(
        # OPENAI_API_KEY is the name OpenAI-compatible clients expect.
        # AMD_API_KEY is accepted as an alias so a Token Lab key can be
        # named for what it is.
        openai_api_key=_optional("OPENAI_API_KEY") or _optional("AMD_API_KEY"),
        openai_base_url=os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL).strip()
        or DEFAULT_BASE_URL,
        amd_model=os.environ.get("AMD_MODEL", DEFAULT_AMD_MODEL).strip() or DEFAULT_AMD_MODEL,
        embedding_model=os.environ.get("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip()
        or DEFAULT_EMBEDDING_MODEL,
        request_timeout_seconds=timeout,
        log_level=os.environ.get("LOG_LEVEL", "INFO"),
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./agentforge.db"),
        # "vector": agentic retrieval. Embeddings are local (see
        # app/llm/embeddings.py). The AMD chat model plans and judges
        # retrieval. A failed AMD call falls back to keyword search.
        # "keyword": skip embeddings and the AMD retrieval calls.
        rag_mode=os.environ.get("RAG_MODE", "vector"),
    )


settings = load_settings()
