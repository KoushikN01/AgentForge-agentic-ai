"""
Tests for app.core.config.

These need no AMD API key and no network access — they just check that
environment variables get read into a Settings object correctly.
"""

from app.core.config import DEFAULT_AMD_MODEL, DEFAULT_BASE_URL, DEFAULT_EMBEDDING_MODEL, load_settings


def test_defaults_when_no_env_var_set(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AMD_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("AMD_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("AMD_REQUEST_TIMEOUT_SECONDS", raising=False)

    result = load_settings()

    assert result.openai_api_key is None
    assert result.openai_base_url == DEFAULT_BASE_URL
    assert result.amd_model == DEFAULT_AMD_MODEL
    assert result.embedding_model == DEFAULT_EMBEDDING_MODEL
    assert result.request_timeout_seconds == 60.0


def test_reads_openai_api_key_from_env(monkeypatch):
    monkeypatch.delenv("AMD_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-123")

    result = load_settings()

    assert result.openai_api_key == "test-key-123"


def test_reads_amd_api_key_as_alias(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("AMD_API_KEY", "amd-test-key-456")

    result = load_settings()

    assert result.openai_api_key == "amd-test-key-456"


def test_openai_api_key_takes_precedence_over_amd_alias(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("AMD_API_KEY", "amd-key")

    result = load_settings()

    assert result.openai_api_key == "openai-key"


def test_base_url_is_overridable(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://custom-endpoint.example.com/v1")

    result = load_settings()

    assert result.openai_base_url == "https://custom-endpoint.example.com/v1"


def test_amd_model_is_overridable(monkeypatch):
    monkeypatch.setenv("AMD_MODEL", "Some-Other-Model")

    result = load_settings()

    assert result.amd_model == "Some-Other-Model"


def test_embedding_model_is_overridable(monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "some-other-embedding-model")

    result = load_settings()

    assert result.embedding_model == "some-other-embedding-model"


def test_request_timeout_defaults_to_60(monkeypatch):
    monkeypatch.delenv("AMD_REQUEST_TIMEOUT_SECONDS", raising=False)

    result = load_settings()

    assert result.request_timeout_seconds == 60.0


def test_request_timeout_is_overridable(monkeypatch):
    monkeypatch.setenv("AMD_REQUEST_TIMEOUT_SECONDS", "120.5")

    result = load_settings()

    assert result.request_timeout_seconds == 120.5


def test_request_timeout_invalid_value_falls_back_to_60(monkeypatch):
    monkeypatch.setenv("AMD_REQUEST_TIMEOUT_SECONDS", "not-a-number")

    result = load_settings()

    assert result.request_timeout_seconds == 60.0


def test_log_level_defaults_to_info(monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    result = load_settings()

    assert result.log_level == "INFO"


def test_log_level_is_overridable(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    result = load_settings()

    assert result.log_level == "DEBUG"


def test_default_database_url_when_no_env_var_set(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    result = load_settings()

    assert result.database_url == "sqlite:///./agentforge.db"


def test_database_url_is_overridable(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/agentforge")

    result = load_settings()

    assert result.database_url == "postgresql://user:pass@localhost/agentforge"


def test_default_rag_mode_is_vector(monkeypatch):
    monkeypatch.delenv("RAG_MODE", raising=False)
    assert load_settings().rag_mode == "vector"


def test_rag_mode_is_overridable(monkeypatch):
    monkeypatch.setenv("RAG_MODE", "keyword")
    assert load_settings().rag_mode == "keyword"