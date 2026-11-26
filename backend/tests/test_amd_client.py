"""
Tests for app.llm.amd.

IMPORTANT — what these tests do and don't prove:
These tests mock the `openai.OpenAI` client entirely, so they verify that
AMDClient builds the right requests and handles responses/errors
correctly. They do NOT prove that a real call to the live AMD Token Lab
API works — that needs a real OPENAI_API_KEY and network access, neither
of which is available in this environment. See BUILD_VERIFICATION.md.
"""

from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.llm.amd import AMDClient, AMDConfigError, AMDRequestError


def make_settings(api_key: str | None = "fake-test-key") -> Settings:
    return Settings(
        openai_api_key=api_key,
        openai_base_url="https://api.tokenlab.amd.com/v1",
        amd_model="DeepSeek-V4-Flash",
        embedding_model="all-MiniLM-L6-v2",
        request_timeout_seconds=60.0,
        database_url="sqlite:///:memory:",
        log_level="INFO",
        rag_mode="vector",
    )


class SampleSchema(BaseModel):
    answer: str
    confidence: float


def test_raises_config_error_when_no_api_key():
    with pytest.raises(AMDConfigError, match="OPENAI_API_KEY"):
        AMDClient(config=make_settings(api_key=None))


def test_raises_config_error_when_api_key_is_empty_string():
    with pytest.raises(AMDConfigError, match="OPENAI_API_KEY"):
        AMDClient(config=make_settings(api_key=""))


@patch("app.llm.amd.OpenAI")
def test_init_uses_config_model_and_base_url(mock_openai_cls):
    mock_openai_cls.return_value = MagicMock()
    config = make_settings()

    client = AMDClient(config=config)

    mock_openai_cls.assert_called_once_with(
        api_key="fake-test-key",
        base_url="https://api.tokenlab.amd.com/v1",
        timeout=60.0,
    )
    assert client._model == "DeepSeek-V4-Flash"


@patch("app.llm.amd.OpenAI")
def test_generate_text_returns_response_content(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="the answer"))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())
    result = client.generate_text("What is 2+2?")

    assert result == "the answer"
    # Check the model name from config was actually used in the call.
    _, kwargs = mock_openai_cls.return_value.chat.completions.create.call_args
    assert kwargs["model"] == "DeepSeek-V4-Flash"
    assert kwargs["messages"] == [{"role": "user", "content": "What is 2+2?"}]


@patch("app.llm.amd.OpenAI")
def test_generate_text_includes_system_instruction_when_provided(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="result"))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())
    client.generate_text("prompt", system_instruction="You are a careful assistant.")

    _, kwargs = mock_openai_cls.return_value.chat.completions.create.call_args
    assert kwargs["messages"] == [
        {"role": "system", "content": "You are a careful assistant."},
        {"role": "user", "content": "prompt"},
    ]


@patch("app.llm.amd.OpenAI")
def test_generate_text_raises_on_empty_response(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content=""))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="empty response"):
        client.generate_text("hello")


@patch("app.llm.amd.OpenAI")
def test_generate_text_raises_on_no_choices(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = []
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="empty response"):
        client.generate_text("hello")


@patch("app.llm.amd.OpenAI")
def test_generate_text_wraps_openai_errors_as_amd_request_error(mock_openai_cls):
    from openai import APIError as OpenAIAPIError

    mock_request = MagicMock()
    mock_openai_cls.return_value.chat.completions.create.side_effect = OpenAIAPIError(
        "network exploded", request=mock_request, body=None
    )

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="network exploded"):
        client.generate_text("hello")


@patch("app.llm.amd.OpenAI")
def test_generate_structured_parses_json_into_model(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"answer": "42", "confidence": 0.9}'))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())
    result = client.generate_structured("What is the answer?", SampleSchema)

    assert isinstance(result, SampleSchema)
    assert result.answer == "42"
    assert result.confidence == 0.9

    # Check the request actually asked AMD for a JSON object matching our keys.
    _, kwargs = mock_openai_cls.return_value.chat.completions.create.call_args
    assert kwargs["response_format"] == {"type": "json_object"}
    assert kwargs["model"] == "DeepSeek-V4-Flash"
    # The system message should contain an example-shaped contract (not a
    # raw JSON Schema dump — that caused some AMD models to echo schema).
    system_content = kwargs["messages"][0]["content"]
    assert '"answer"' in system_content
    assert '"confidence"' in system_content
    assert "Example shape" in system_content
    assert "Do NOT return JSON Schema" in system_content


@patch("app.llm.amd.OpenAI")
def test_generate_structured_includes_system_instruction_in_prompt(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"answer": "x", "confidence": 0.1}'))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())
    client.generate_structured("prompt", SampleSchema, system_instruction="You are a RAG agent.")

    _, kwargs = mock_openai_cls.return_value.chat.completions.create.call_args
    system_content = kwargs["messages"][0]["content"]
    assert "You are a RAG agent." in system_content
    assert "Example shape" in system_content


@patch("app.llm.amd.OpenAI")
def test_generate_structured_raises_on_malformed_json(mock_openai_cls):
    bad = MagicMock(choices=[MagicMock(message=MagicMock(content="not valid json"))])
    still_bad = MagicMock(choices=[MagicMock(message=MagicMock(content="still not json"))])
    mock_openai_cls.return_value.chat.completions.create.side_effect = [bad, still_bad]

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="invalid JSON"):
        client.generate_structured("hello", SampleSchema)


@patch("app.llm.amd.OpenAI")
def test_generate_structured_repairs_invalid_first_response(mock_openai_cls):
    bad = MagicMock(choices=[MagicMock(message=MagicMock(content='{"description": "schema echo"}'))])
    good = MagicMock(
        choices=[MagicMock(message=MagicMock(content='{"answer": "fixed", "confidence": 0.8}'))]
    )
    mock_openai_cls.return_value.chat.completions.create.side_effect = [bad, good]

    client = AMDClient(config=make_settings())
    result = client.generate_structured("hello", SampleSchema)

    assert result.answer == "fixed"
    assert result.confidence == 0.8
    assert mock_openai_cls.return_value.chat.completions.create.call_count == 2


@patch("app.llm.amd.OpenAI")
def test_generate_structured_raises_on_empty_response(mock_openai_cls):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content=""))]
    mock_openai_cls.return_value.chat.completions.create.return_value = mock_response

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="empty response"):
        client.generate_structured("hello", SampleSchema)


@patch("app.llm.amd.OpenAI")
def test_generate_structured_wraps_openai_errors_as_amd_request_error(mock_openai_cls):
    from openai import APIError as OpenAIAPIError

    mock_request = MagicMock()
    # Use a non-transient error so the client does not sleep/retry.
    mock_openai_cls.return_value.chat.completions.create.side_effect = OpenAIAPIError(
        "invalid_request: bad model", request=mock_request, body=None
    )

    client = AMDClient(config=make_settings())

    with pytest.raises(AMDRequestError, match="invalid_request"):
        client.generate_structured("hello", SampleSchema)


@patch("app.llm.amd.OpenAI")
@patch("app.llm.amd.time.sleep", return_value=None)
def test_generate_text_retries_transient_503(mock_sleep, mock_openai_cls):
    from openai import APIError as OpenAIAPIError

    mock_request = MagicMock()
    fail = OpenAIAPIError(
        "Error code: 503 - The model service is temporarily unavailable.",
        request=mock_request,
        body=None,
    )
    ok = MagicMock(choices=[MagicMock(message=MagicMock(content="recovered"))])
    mock_openai_cls.return_value.chat.completions.create.side_effect = [fail, fail, ok]

    client = AMDClient(config=make_settings())
    assert client.generate_text("ping") == "recovered"
    assert mock_openai_cls.return_value.chat.completions.create.call_count == 3
    assert mock_sleep.call_count == 2


@patch("app.llm.amd.OpenAI")
@patch("app.llm.embeddings.embed_texts")
def test_embed_texts_delegates_to_local_embedding_module(mock_local_embed, mock_openai_cls):
    """AMDClient.embed_texts delegates to the local sentence-transformers module."""
    mock_local_embed.return_value = [[0.1, 0.2, 0.3]]
    mock_openai_cls.return_value = MagicMock()

    client = AMDClient(config=make_settings())
    result = client.embed_texts(["hello"], task_type="RETRIEVAL_QUERY")

    assert result == [[0.1, 0.2, 0.3]]
    # The local embedding module should have been called with the texts.
    # task_type is passed through for interface compatibility.
    mock_local_embed.assert_called_once_with(["hello"])