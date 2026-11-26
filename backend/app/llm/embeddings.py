"""
Local semantic embeddings for the RAG pipeline.

Uses the `sentence-transformers` library to produce real semantic
embeddings on-device. This replaces the old AMD embeddings (which
were 768-dimensional and produced by Google's gemini-embedding-001
model) with a local model — by default all-MiniLM-L6-v2, which produces
384-dimensional embeddings.

WHY LOCAL EMBEDDINGS?
  AMD Token Lab's OpenAI-compatible API does not expose an embeddings
  endpoint. Rather than depend on a remote embedding provider, we
  embed locally. This is:
    * zero-cost
    * deterministic (same text -> same vector, every run)
    * private (text never leaves the machine)
    * offline (no network dependency for retrieval)

MODEL
  Default: all-MiniLM-L6-v2 (384-dim). Override with the EMBEDDING_MODEL
  environment variable.

  The model is loaded LAZILY: importing this module does NOT download or
  load the model. It is only loaded the first time embed_texts() is
  actually called.

DIMENSIONS
  all-MiniLM-L6-v2 produces 384-dimensional vectors. The previous AMD
  embedding model produced 768-dimensional vectors. Chroma collections
  are built fresh (in-memory) on every ingest, so there is no risk of
  mixing old and new vectors in the same collection — each collection
  is rebuilt from scratch with vectors from a single model.
"""

import logging
from typing import TYPE_CHECKING

# Defer the heavy import until the model is actually needed.
if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

# Default model name (384-dimensional). Override with EMBEDDING_MODEL.
DEFAULT_EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
DEFAULT_DIMENSIONS = 384

# Model names we know produce 384-dim embeddings (used for validation).
_KNOWN_384_DIM_MODELS = {
    "all-MiniLM-L6-v2",
    "all-MiniLM-L12-v2",
    "paraphrase-MiniLM-L6-v2",
    "paraphrase-multilingual-MiniLM-L12-v2",
}

# Model names we know produce 768-dim embeddings.
_KNOWN_768_DIM_MODELS = {
    "all-mpnet-base-v2",
    "BAAI/bge-base-en-v1.5",
    "BAAI/bge-base-en",
    "sentence-transformers/all-mpnet-base-v2",
    "thenlper/gte-base",
}

_model_instance = None
_model_name_loaded = None


class EmbeddingError(Exception):
    """Raised when the embedding model cannot be loaded or used."""


def _get_model(model_name: str | None = None) -> "SentenceTransformer":
    """
    Lazily load the sentence-transformers model.

    The model is loaded on first use and cached for the lifetime of the
    process. Importing this module does NOT trigger a download.
    """
    global _model_instance, _model_name_loaded

    if model_name is None:
        model_name = DEFAULT_EMBEDDING_MODEL_NAME

    # Return cached instance if we already loaded this model.
    if _model_instance is not None and _model_name_loaded == model_name:
        return _model_instance

    try:
        # Lazy import — only pulls in torch/transformers when needed.
        from sentence_transformers import SentenceTransformer

        logger.info("Loading embedding model: %s", model_name)
        _model_instance = SentenceTransformer(model_name)
        _model_name_loaded = model_name
        return _model_instance
    except ImportError as exc:
        raise EmbeddingError(
            "sentence-transformers is not installed. Run: pip install sentence-transformers"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - wrap any load failure with a clear message
        raise EmbeddingError(
            f"Failed to load embedding model '{model_name}': {exc}. "
            f"Check that the model name is correct and that you have "
            f"internet access for the first download."
        ) from exc


def _normalize_vector(vector: list[float]) -> list[float]:
    """L2-normalize a vector."""
    norm = sum(v * v for v in vector) ** 0.5
    if norm > 0:
        return [v / norm for v in vector]
    return vector


def embed_local(text: str, model_name: str | None = None) -> list[float]:
    """
    Embed a single text string and return its normalized embedding vector.

    Args:
        text: The text to embed.
        model_name: Optional override for the model name. Defaults to
            the configured model (all-MiniLM-L6-v2).

    Returns:
        A normalized list of floats (384-dim for the default model).
    """
    return embed_texts([text], model_name=model_name)[0]


def embed_texts(texts: list[str], model_name: str | None = None) -> list[list[float]]:
    """
    Embed a list of texts and return a list of normalized embedding vectors.

    Handles empty input safely by returning an empty list.

    Args:
        texts: List of strings to embed.
        model_name: Optional override for the model name. Defaults to
            the configured model (all-MiniLM-L6-v2).

    Returns:
        List of normalized embedding vectors (one per input text).
    """
    if not texts:
        return []

    model = _get_model(model_name)

    # Convert to a list of strings (SentenceTransformer accepts str or
    # list[str], but we want to be explicit and safe).
    text_list = [str(t) for t in texts]

    # Encode in a single batch. sentence-transformers handles batching
    # internally; we use a reasonable batch size for memory efficiency.
    vectors = model.encode(text_list, normalize_embeddings=True, show_progress_bar=False)

    # Convert numpy arrays to plain Python lists for JSON compatibility.
    return [v.tolist() for v in vectors]


def get_embedding_dimension(model_name: str | None = None) -> int:
    """
    Return the embedding dimension for the given (or default) model.

    This loads the model if not already loaded. Used by the RAG pipeline
    to verify dimension consistency before querying.
    """
    model = _get_model(model_name)
    try:
        probe = model.encode(["probe"])
        return len(probe[0])
    except Exception:  # noqa: BLE001 - fall back to known model names
        model_str = str(model)
        if any(name in model_str for name in _KNOWN_384_DIM_MODELS):
            return 384
        if any(name in model_str for name in _KNOWN_768_DIM_MODELS):
            return 768
        return DEFAULT_DIMENSIONS  # best guess


def reset_model_cache() -> None:
    """Reset the cached model instance. Useful for tests."""
    global _model_instance, _model_name_loaded
    _model_instance = None
    _model_name_loaded = None
