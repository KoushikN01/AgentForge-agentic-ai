"""
Tests for app.llm.embeddings.

These tests verify that the local semantic embedding module works correctly.
They use a real sentence-transformers model (all-MiniLM-L6-v2) which is
loaded lazily on first use. The model download happens on first test run;
if the model is already cached locally the tests are fast.

NOTE: These tests require network access for the FIRST download of the
model, but will work offline on subsequent runs (model is cached).
If the model cannot be downloaded, tests will fail with EmbeddingError.
"""

import math

import pytest

from app.llm.embeddings import (
    DEFAULT_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL_NAME,
    EmbeddingError,
    embed_local,
    embed_texts,
    get_embedding_dimension,
    reset_model_cache,
)


@pytest.fixture(autouse=True)
def reset_cache():
    """Reset the model cache between tests so each test starts fresh."""
    reset_model_cache()
    yield
    reset_model_cache()


def test_default_embedding_model_is_all_minilm_l6_v2():
    assert DEFAULT_EMBEDDING_MODEL_NAME == "all-MiniLM-L6-v2"
    assert DEFAULT_DIMENSIONS == 384


def test_embed_local_returns_384_dim_normalized_vector():
    vector = embed_local("hello world")

    assert len(vector) == 384
    # The vector must be L2-normalized (unit length).
    norm = math.sqrt(sum(v * v for v in vector))
    assert norm == pytest.approx(1.0, rel=1e-3)


def test_embed_texts_returns_matching_number_of_vectors():
    texts = ["first document", "second document", "third document"]
    vectors = embed_texts(texts)

    assert len(vectors) == len(texts)
    for vector in vectors:
        assert len(vector) == 384


def test_embed_texts_handles_empty_input():
    assert embed_texts([]) == []


def test_embed_texts_returns_different_vectors_for_different_texts():
    v1 = embed_texts(["login error"])[0]
    v2 = embed_texts(["order tax calculation"])[0]

    # Different texts should produce different vectors.
    assert v1 != v2


def test_embed_texts_returns_similar_vectors_for_similar_texts():
    v1 = embed_texts(["how to fix the login"])[0]
    v2 = embed_texts(["login is failing"])[0]
    v3 = embed_texts(["banana muffin recipe"])[0]

    # Cosine similarity: similar texts should be closer than unrelated ones.
    def cos_sim(a, b):
        dot = sum(x * y for x, y in zip(a, b))
        return dot  # vectors are already normalized

    sim_similar = cos_sim(v1, v2)
    sim_unrelated = cos_sim(v1, v3)

    assert sim_similar > sim_unrelated


def test_embed_texts_is_deterministic():
    v1 = embed_texts(["same text"])[0]
    v2 = embed_texts(["same text"])[0]

    assert v1 == pytest.approx(v2)


def test_embed_texts_handles_non_string_inputs():
    # Should not crash with bytes or ints — we convert to str.
    vectors = embed_texts(["text", 123, b"bytes"])
    assert len(vectors) == 3


def test_get_embedding_dimension_returns_384():
    dim = get_embedding_dimension()
    assert dim == 384


def test_embed_texts_accepts_model_name_override():
    # Overriding with the same model should work fine.
    vectors = embed_texts(["test"], model_name="all-MiniLM-L6-v2")
    assert len(vectors) == 1
    assert len(vectors[0]) == 384


def test_embed_texts_raises_clear_error_for_invalid_model():
    with pytest.raises(EmbeddingError, match="Failed to load embedding model"):
        embed_texts(["test"], model_name="this-model-does-not-exist-12345")


def test_embed_local_returns_same_as_embed_texts():
    single = embed_local("test sentence")
    batch = embed_texts(["test sentence"])[0]
    assert single == pytest.approx(batch)
