from functools import lru_cache
import json
import os
import re
from typing import TypeVar

from groq import APIStatusError, APITimeoutError, Groq
from groq.types.chat import ChatCompletionMessage
from pydantic import BaseModel

from app.core.config import settings


ResponseModel = TypeVar("ResponseModel", bound=BaseModel)


class StructuredResponseError(ValueError):
    """The provider returned a structured response without usable data."""


_JSON_FENCE = re.compile(r"(`{3,})[ \t]*(?:json)?[ \t]*\r?\n(.*?)\r?\n\1[ \t]*", re.IGNORECASE | re.DOTALL)


def _decode_json(text: str):
    candidate = text.strip().lstrip("\ufeff").strip()
    fence = _JSON_FENCE.fullmatch(candidate)
    if fence:
        candidate = fence[2]

    def unique_object(pairs):
        value = {}
        for key, entry in pairs:
            if key in value:
                raise ValueError("Duplicate JSON field.")
            value[key] = entry
        return value

    return json.loads(candidate, strict=False, object_pairs_hook=unique_object)


def parse_structured_content(text: str, schema: type[ResponseModel]) -> ResponseModel | None:
    """Read a complete JSON envelope in message content, separate from answer Markdown."""
    text = text.strip().lstrip("\ufeff").strip()
    fields = "|".join(re.escape(name) for name in schema.model_fields)
    key = re.compile(rf"(?<!\w)(?:[\"'](?:{fields})[\"']|(?:{fields}))\s*:")
    has_envelope_keys = bool(
        (text.startswith(('"', "'")) and key.match(text))
        or (("{" in text or text.startswith("```")) and key.search(text))
    )
    looks_like_json = text.startswith("{") or bool(re.match(r"`{3,}[ \t]*json\b", text, re.IGNORECASE))
    if not (has_envelope_keys or looks_like_json):
        return None
    try:
        result = _decode_json(text)
        if isinstance(result, dict) and schema.model_fields.keys() & result.keys():
            return schema.model_validate(result)
        if has_envelope_keys:
            raise ValueError("Expected a response object.")
        return None
    except (ValueError, RecursionError):
        raise StructuredResponseError("The provider returned an invalid response envelope.") from None


def _tool_definition(schema: type[BaseModel]) -> dict:
    source = schema.model_json_schema()
    definitions = source.pop("$defs", {})
    name = source.pop("title")
    description = source.pop("description", "")

    def expand(node):
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            reference = node["$ref"].rsplit("/", 1)[-1]
            node = {**definitions[reference], **{key: value for key, value in node.items() if key != "$ref"}}
        # Preserve properties named "title" while stripping schema display titles.
        return {key: expand(value) for key, value in node.items()
                if key != "title" or isinstance(value, dict)}

    return {"type": "function", "function": {
        "name": name, "description": description, "parameters": expand(source),
    }}


class GroqProvider:
    def __init__(self, client: Groq, model: str):
        self._client = client
        self._model = model

    def _complete(self, prompt: str, **options) -> ChatCompletionMessage:
        response = self._client.chat.completions.create(
            model=self._model, messages=[{"role": "user", "content": prompt}],
            temperature=0.1, n=1, stop=None, stream=False, **options,
        )
        return response.choices[0].message

    def generate_text(self, prompt: str) -> str:
        return self._complete(prompt).content or ""

    def generate_structured(self, prompt: str, schema: type[ResponseModel]) -> ResponseModel | None:
        tool = _tool_definition(schema)
        name = tool["function"]["name"]
        message = self._complete(
            prompt, tools=[tool], tool_choice={"type": "function", "function": {"name": name}},
        )
        if not message.tool_calls:
            return parse_structured_content(message.content or "", schema)

        # The old parser chose the first decodable call, then validated its schema.
        for call in message.tool_calls:
            try:
                arguments = _decode_json(call.function.arguments)
            except (AttributeError, TypeError, ValueError, RecursionError):
                continue
            if call.function.name != name:
                raise StructuredResponseError("Groq returned an unexpected response tool.")
            return schema.model_validate(arguments or {})
        raise StructuredResponseError("Groq returned no decodable tool arguments.")


def _matches_provider_error(error: Exception, status: int, codes: set[str]) -> bool:
    if not isinstance(error, APIStatusError):
        return False
    if error.status_code == status:
        return True
    if not isinstance(error.body, dict):
        return False
    details = error.body.get("error", error.body)
    if not isinstance(details, dict):
        return False
    return any(
        isinstance(value, str) and value.lower() in codes
        for value in (details.get("code"), details.get("type"))
    )


def is_quota_error(error: Exception) -> bool:
    return _matches_provider_error(error, 429, {
        "rate_limit_exceeded", "quota_exceeded", "insufficient_quota", "resource_exhausted",
    })


def is_transient_error(error: Exception) -> bool:
    return isinstance(error, APITimeoutError) or _matches_provider_error(error, 503, {
        "service_unavailable", "unavailable", "timeout", "deadline_exceeded",
    })


@lru_cache(maxsize=8)
def get_llm(model: str | None = None) -> GroqProvider:
    """Reuse a client for each model in the fallback chain."""
    client = Groq(
        api_key=settings.GROQ_API_KEY, base_url=os.getenv("GROQ_API_BASE"),
        timeout=None, max_retries=2,
    )
    return GroqProvider(client, model or settings.LLM_MODEL)
