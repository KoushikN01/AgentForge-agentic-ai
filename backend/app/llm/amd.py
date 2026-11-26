"""
AMD Token Lab client.

This is the ONLY file in AgentForge that talks to AMD Token Lab directly.
Every agent calls methods on AMDClient instead of importing the `openai`
SDK itself. That means if we ever wanted to swap in a different model
provider, this is the one file that would need to change.

Uses the `openai` Python package (v1.30+) which is OpenAI-compatible and
works with AMD Token Lab's `/v1` OpenAI-compatible endpoint:

    pip install openai
    from openai import OpenAI

AMD Token Lab serves an OpenAI-compatible chat-completions API. Structured
output is requested by asking the model to return JSON matching a Pydantic
schema, then validating the response with Pydantic. The model supports
JSON response format.

Get an AMD Token Lab API key from the AMD Token Lab dashboard and put it
in your .env file as OPENAI_API_KEY=... (or AMD_API_KEY=...). See
.env.example.
"""

import json
import re
import time
from typing import Any, TypeVar

from openai import OpenAI
from openai import APIError as OpenAIAPIError
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

# Generic type for structured-output responses: generate_structured() is
# given a Pydantic model class and hands back an instance of that class.
ModelT = TypeVar("ModelT", bound=BaseModel)

# How many times to retry transient AMD outages (503 / 429) before giving up.
_TRANSIENT_RETRIES = 4
_TRANSIENT_BASE_DELAY_SECONDS = 2.0


def _example_value_for_field(field_name: str, field_info: Any, schema_props: dict) -> Any:
    """Build a tiny placeholder value so the model sees values, not schema."""
    prop = schema_props.get(field_name, {})
    field_type = prop.get("type")
    any_of = prop.get("anyOf") or prop.get("allOf") or []
    if field_type is None and any_of:
        for option in any_of:
            if isinstance(option, dict) and option.get("type") and option.get("type") != "null":
                field_type = option.get("type")
                prop = option
                break

    if field_type == "array":
        item = prop.get("items", {})
        item_type = item.get("type", "string")
        if item_type == "string":
            return ["example item"]
        if item_type == "number" or item_type == "integer":
            return [1]
        if item_type == "boolean":
            return [True]
        return [{}]
    if field_type == "integer":
        return 1
    if field_type == "number":
        return 0.5
    if field_type == "boolean":
        return True
    # Default string (and unknown) fields.
    description = ""
    if field_info is not None and getattr(field_info, "description", None):
        description = field_info.description
    return f"example {field_name}" if not description else f"<{description}>"


def _compact_output_contract(response_model: type[BaseModel]) -> str:
    """
    Tell the model what JSON object to return using a filled example object.

    Dumping the raw JSON Schema into the prompt caused DeepSeek on AMD Token
    Lab to sometimes echo the schema (keys like description/type) instead of
    returning actual field values. An example object is much more reliable.
    """
    schema = response_model.model_json_schema()
    props = schema.get("properties", {})
    example: dict[str, Any] = {}
    for name, field in response_model.model_fields.items():
        example[name] = _example_value_for_field(name, field, props)

    required = schema.get("required") or list(example.keys())
    return (
        f"Return ONLY a single JSON object with these exact top-level keys: "
        f"{', '.join(required)}.\n"
        f"Fill in real values for the task. Do NOT return JSON Schema, "
        f"do NOT nest fields under 'properties', and do NOT use keys like "
        f"'type', 'title', or 'description' as the payload.\n"
        f"Example shape (replace the example values with your answer):\n"
        f"{json.dumps(example, indent=2)}\n"
        f"Only return valid JSON, no markdown fences, no other text."
    )


def _extract_json_object(text: str) -> str:
    """Strip markdown fences / leading prose and return the JSON object text."""
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def _is_transient_amd_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(
        token in message
        for token in (
            "503",
            "429",
            "temporarily unavailable",
            "service unavailable",
            "rate limit",
            "timeout",
            "timed out",
        )
    )


class AMDConfigError(Exception):
    """Raised when AMD Token Lab can't be used because it isn't configured
    correctly — e.g. no API key set. This is a setup problem, not a
    network/API problem, so we raise it separately."""


class AMDRequestError(Exception):
    """Raised when a request to the AMD Token Lab API itself fails — network
    error, invalid request, rate limit, etc. Wraps the original SDK
    exception so callers get one consistent error type to handle."""


class AMDClient:
    """
    Wrapper around openai.OpenAI pointed at AMD Token Lab, with methods:

    - generate_text(...)       -> plain string response
    - generate_structured(...) -> a validated Pydantic object

    Agents use generate_structured() whenever they need reliable,
    parseable output (e.g. "give me a RootCause"), and generate_text()
    for free-form reasoning or summaries.
    """

    def __init__(self, config: Settings = settings):
        if not config.openai_api_key:
            raise AMDConfigError(
                "OPENAI_API_KEY (or AMD_API_KEY) is not set. Get a key from "
                "the AMD Token Lab dashboard and add it to your .env file "
                "(see .env.example)."
            )

        self._model = config.amd_model
        self._base_url = config.openai_base_url
        self._timeout = config.request_timeout_seconds

        # The OpenAI SDK does the actual HTTP calls to AMD Token Lab.
        # We never log config.openai_api_key anywhere in this file.
        self._client = OpenAI(
            api_key=config.openai_api_key,
            base_url=config.openai_base_url,
            timeout=config.request_timeout_seconds,
        )

    def _chat_completion(self, messages: list[dict], *, json_mode: bool = False):
        """Call chat.completions with retries for transient AMD outages."""
        last_error: Exception | None = None
        for attempt in range(_TRANSIENT_RETRIES + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "max_tokens": 2048,
                }
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                return self._client.chat.completions.create(**kwargs)
            except OpenAIAPIError as exc:
                last_error = exc
                if attempt >= _TRANSIENT_RETRIES or not _is_transient_amd_error(exc):
                    raise
                delay = _TRANSIENT_BASE_DELAY_SECONDS * (2**attempt)
                logger.warning(
                    "AMD transient error (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1,
                    _TRANSIENT_RETRIES + 1,
                    delay,
                    exc,
                )
                time.sleep(delay)
        assert last_error is not None
        raise last_error

    def generate_text(self, prompt: str, system_instruction: str | None = None) -> str:
        """
        Send a prompt to AMD Token Lab and get back plain text.

        system_instruction sets the model's persona/role for this call
        (e.g. "You are a careful software debugging assistant.").
        """
        logger.info("Calling AMD model=%s for generate_text", self._model)
        try:
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

            response = self._chat_completion(messages, json_mode=False)
        except OpenAIAPIError as exc:
            logger.error("AMD request failed: %s", exc)
            raise AMDRequestError(f"AMD generate_text call failed: {exc}") from exc

        content = response.choices[0].message.content if response.choices else None
        if not content:
            raise AMDRequestError(
                "AMD returned an empty response (it may have been blocked "
                "by safety filters, or the model returned no candidates)."
            )
        return content

    def generate_structured(
        self,
        prompt: str,
        response_model: type[ModelT],
        system_instruction: str | None = None,
    ) -> ModelT:
        """
        Send a prompt to AMD Token Lab and get back a validated instance of
        `response_model` (a Pydantic BaseModel subclass).

        Example:
            class Triage(BaseModel):
                severity: str
                reasoning: str

            result = client.generate_structured("...", Triage)
            result.severity  # a real, validated Triage instance

        Uses JSON mode plus a compact example-shaped contract (not a raw
        JSON Schema dump). If the first response fails Pydantic validation,
        one repair attempt is made with the validation error included.
        """
        logger.info(
            "Calling AMD model=%s for generate_structured (%s)",
            self._model,
            response_model.__name__,
        )

        contract = _compact_output_contract(response_model)
        system_content = (
            f"{system_instruction}\n\n{contract}" if system_instruction else contract
        )
        messages = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": prompt},
        ]

        try:
            response = self._chat_completion(messages, json_mode=True)
        except OpenAIAPIError as exc:
            logger.error("AMD request failed: %s", exc)
            raise AMDRequestError(
                f"AMD generate_structured call failed: {exc}"
            ) from exc

        content = response.choices[0].message.content if response.choices else None
        if not content:
            raise AMDRequestError("AMD returned an empty response.")

        try:
            return response_model.model_validate_json(_extract_json_object(content))
        except (ValidationError, json.JSONDecodeError, ValueError) as first_error:
            logger.warning(
                "AMD structured output failed validation for %s; attempting repair. Error: %s",
                response_model.__name__,
                first_error,
            )
            repair_messages = messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": (
                        "Your previous response was invalid for the required JSON object.\n"
                        f"Validation error:\n{first_error}\n\n"
                        f"{contract}"
                    ),
                },
            ]
            try:
                repair_response = self._chat_completion(repair_messages, json_mode=True)
            except OpenAIAPIError as exc:
                logger.error("AMD repair request failed: %s", exc)
                raise AMDRequestError(
                    f"AMD generate_structured call failed: {exc}"
                ) from exc

            repair_content = (
                repair_response.choices[0].message.content if repair_response.choices else None
            )
            if not repair_content:
                raise AMDRequestError("AMD returned an empty response during repair.") from first_error

            try:
                return response_model.model_validate_json(_extract_json_object(repair_content))
            except (ValidationError, json.JSONDecodeError, ValueError) as repair_error:
                raise AMDRequestError(
                    f"AMD generate_structured returned invalid JSON for "
                    f"{response_model.__name__}: {repair_error}"
                ) from repair_error

    def embed_texts(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        """
        Embed texts using the local embedding model (see app/llm/embeddings.py).

        This method exists to keep the AMDClient interface consistent with the
        old AMDClient interface (which had embed_texts as part of the
        client). The actual embedding computation is done locally via
        app/llm/embeddings.embed_texts() — AMD Token Lab's OpenAI-compatible
        API doesn't provide a remote embeddings endpoint, so embeddings are
        computed on-device.

        `task_type` is accepted for interface compatibility but is not
        used — the local embedding model does not distinguish between
        query and document embeddings.
        """
        from app.llm.embeddings import embed_texts as local_embed_texts

        logger.info(
            "Calling local embedding model for embed_texts (%d texts)",
            len(texts),
        )
        return local_embed_texts(texts)
