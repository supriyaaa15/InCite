"""Exercise the production Groq boundary and fallback policies over mock HTTP."""

import asyncio
from hashlib import sha256
from inspect import isawaitable
import json
from threading import Event
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
from pydantic import ValidationError
import pytest

from app.core import llm
from app.core.config import settings
from app.services import chat_service, comparison_service


PRIMARY = "synthetic-primary"
BACKUP = "synthetic-backup"
RESPONDING = "returned-provider-alias"
PROMPT = "Synthetic request\n\nUser: brief context\n\nCitation: sentinel alpha"
BASE_URL = "https://example.invalid"
QA = chat_service.AnswerWithReasoning
COMPARISON = comparison_service._ComparisonResult
RECOMMENDATION = comparison_service._RecommendationResult
RESPONSES = {
    QA.__name__: {
        "answer": " Answer. ", "reasoning": " Evidence. ", "has_supported_answer": True, "used_source_ids": ["S1"],
        "follow_up_questions": ["Next?", " next?"],
    },
    COMPARISON.__name__: {"sections": [{"title": "Summary", "content": "Comparison."}], "sources": ["alpha.pdf", "beta.pdf"]},
    RECOMMENDATION.__name__: {"summary": "Recommendation.", "rankings": [
        {"document_name": "alpha.pdf", "rank": 1, "suitability_label": "Concise", "reason": "Evidence."},
    ]},
}


def completion(message, *, empty_choices=False):
    return httpx.Response(200, json={
        "id": "synthetic", "model": RESPONDING, "object": "chat.completion", "created": 1,
        "choices": [] if empty_choices else [{"index": 0, "finish_reason": "stop", "message": message}],
    })


def text_reply(content):
    return completion({"role": "assistant", "content": content})


def tool_arguments(tool_name, arguments):
    return {"id": "synthetic-tool", "type": "function", "function": {"name": tool_name, "arguments": arguments}}


def tool_reply(*tools):
    return completion({"role": "assistant", "content": None, "tool_calls": list(tools)})


def success(_request, body):
    if "tool_choice" not in body:
        return text_reply(" Plain answer. ")
    name = body["tool_choice"]["function"]["name"]
    return tool_reply(tool_arguments(name, json.dumps(RESPONSES[name])))


def error(status, **details):
    return httpx.Response(status, json={"error": details})


@pytest.fixture
def provider_http(monkeypatch):
    calls = []
    respond = Mock(side_effect=success)

    def unexpected_transport(*args, **kwargs):
        pytest.fail("The provider test attempted real HTTP.")

    async def handle(_transport, request):
        assert str(request.url) == BASE_URL + "/openai/v1/chat/completions"
        body = json.loads(await request.aread())
        calls.append(SimpleNamespace(
            body=body,
            retry=int(request.headers["x-stainless-retry-count"]),
            timeout=request.extensions["timeout"],
        ))
        result = respond(request, body)
        return await result if isawaitable(result) else result

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", unexpected_transport)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    monkeypatch.setenv("GROQ_API_BASE", BASE_URL)
    monkeypatch.setattr(settings, "LLM_MODEL", PRIMARY)
    monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", BACKUP)
    yield SimpleNamespace(calls=calls, respond=respond)


def attempts(provider_http):
    return [(call.body["model"], "tools" in call.body, call.retry) for call in provider_http.calls]


def test_plain_request_and_configured_timeout(provider_http):
    assert llm.get_llm(PRIMARY) is llm.get_llm(PRIMARY)
    assert llm.get_llm(PRIMARY) is not llm.get_llm(BACKUP)
    assert llm.get_llm().generate_text(PROMPT) == " Plain answer. "
    [call] = provider_http.calls
    assert call.body == {
        "model": PRIMARY, "messages": [{"role": "user", "content": PROMPT}],
        "temperature": 0.1, "n": 1, "stop": None, "stream": False,
    }
    assert call.timeout["connect"] == 5
    assert all(29 < call.timeout[phase] <= 30 for phase in ("read", "write", "pool"))


@pytest.mark.parametrize(("schema", "expected_digest"), [
    (QA, "f7d3bef55c1aa3e5aed3ad701d6475684d92e91d34a214554605d84ae1bd716a"),
    (COMPARISON, "a77a99a49e8f3f309fc12c00d64bb9bb7aa96de2ffb131d3d6a801ed0137b0a2"),
    (RECOMMENDATION, "59cbe2e59f2de6457130ba42caf877741231dab965ca9d3ccafdbcfd9a6d10d5"),
])
def test_structured_request_matches_full_expected_body(provider_http, schema, expected_digest):
    result = llm.get_llm(PRIMARY).generate_structured(PROMPT, schema)
    assert result == schema.model_validate(RESPONSES[schema.__name__])
    [call] = provider_http.calls
    # Fingerprint the complete sorted JSON, including tool descriptions and
    # named choice. QA now uses the follow-up/evidence contract. The other
    # two fingerprints still match the legacy 0.3.2 wrapper.
    encoded = json.dumps(call.body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert sha256(encoded).hexdigest() == expected_digest


@pytest.mark.parametrize("arguments", ["{bad", '{"quota": invalid}', ""])
def test_invalid_tool_json_is_a_parse_error(provider_http, arguments):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = tool_reply(tool_arguments(QA.__name__, arguments))
    with pytest.raises(llm.StructuredResponseError) as exc:
        llm.get_llm(PRIMARY).generate_structured(PROMPT, QA)
    assert llm.classify_provider_error(exc.value) == "invalid_output"
    assert attempts(provider_http) == [(PRIMARY, True, 0)]


def test_invalid_tool_can_precede_valid_tool(provider_http):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = tool_reply(
        tool_arguments(QA.__name__, "{bad"), tool_arguments(QA.__name__, json.dumps(RESPONSES[QA.__name__])),
    )
    assert llm.get_llm(PRIMARY).generate_structured(PROMPT, QA) == QA.model_validate(RESPONSES[QA.__name__])
    assert attempts(provider_http) == [(PRIMARY, True, 0)]


def test_tool_without_arguments_is_a_parse_error(provider_http):
    no_arguments = tool_arguments(QA.__name__, "")
    del no_arguments["function"]["arguments"]
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = tool_reply(no_arguments)
    with pytest.raises(llm.StructuredResponseError):
        llm.get_llm(PRIMARY).generate_structured(PROMPT, QA)


@pytest.mark.parametrize("arguments", ["{}", '{"answer":[],"reasoning":[]}'])
def test_pydantic_validates_first_decodable_tool(provider_http, arguments):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = tool_reply(
        tool_arguments(QA.__name__, arguments), tool_arguments(QA.__name__, json.dumps(RESPONSES[QA.__name__])),
    )
    with pytest.raises(ValidationError):
        llm.get_llm(PRIMARY).generate_structured(PROMPT, QA)


def test_unexpected_tool_name_is_a_parse_error(provider_http):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = tool_reply(tool_arguments("unrequested_tool", "{}"))
    with pytest.raises(llm.StructuredResponseError, match="unexpected response tool"):
        llm.get_llm(PRIMARY).generate_structured(PROMPT, QA)


def test_no_tool_and_null_text_keep_their_response_contract(provider_http):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = text_reply(None)
    provider = llm.get_llm(PRIMARY)
    assert provider.generate_structured(PROMPT, QA) is None
    assert provider.generate_text(PROMPT) == ""


def test_empty_choices_still_raise(provider_http):
    provider_http.respond.side_effect = None
    provider_http.respond.return_value = completion(None, empty_choices=True)
    with pytest.raises(llm.StructuredResponseError):
        llm.get_llm(PRIMARY).generate_text(PROMPT)


def provider_failure(request, failure):
    if failure == "timeout":
        raise httpx.ReadTimeout("Synthetic read timeout", request=request)
    if failure == "connection":
        raise httpx.ConnectError("Synthetic connection failure", request=request)
    return error(failure, message="Synthetic provider failure")


@pytest.mark.parametrize("failure", [429, 503, "timeout", "connection"])
@pytest.mark.parametrize("schema", [QA, COMPARISON, RECOMMENDATION])
def test_provider_failures_advance_once_without_plain_retry(provider_http, failure, schema):
    def reply(request, body):
        if body["model"] == PRIMARY:
            return provider_failure(request, failure)
        return success(request, body)

    provider_http.respond.side_effect = reply
    result, model = llm.generate(PROMPT, schema, provider=llm.get_llm, allow_plain=schema is QA)
    assert model == RESPONDING and result is not None
    assert attempts(provider_http) == [(PRIMARY, True, 0), (BACKUP, True, 0)]


@pytest.mark.parametrize("status", [401, 403, 404])
@pytest.mark.parametrize("schema", [QA, COMPARISON, RECOMMENDATION])
def test_permanent_errors_stop_after_one_outbound_attempt(provider_http, status, schema):
    provider_http.respond.side_effect = lambda *_: error(status, message="Synthetic permanent failure")
    with pytest.raises(llm.GenerationUnavailable):
        llm.generate(PROMPT, schema, provider=llm.get_llm, allow_plain=schema is QA)
    assert attempts(provider_http) == [(PRIMARY, True, 0)]


def test_request_budget_includes_plain_fallback_and_backup(provider_http, monkeypatch):
    monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", f"{BACKUP},unused-model")
    provider_http.respond.side_effect = lambda *_: text_reply(None)
    assert chat_service._invoke_with_fallback(PROMPT)[0] is None
    assert attempts(provider_http) == [
        (PRIMARY, True, 0), (PRIMARY, False, 0), (BACKUP, True, 0), (BACKUP, False, 0),
    ]


@pytest.mark.parametrize("schema", [QA, COMPARISON, RECOMMENDATION])
def test_total_deadline_does_not_wait_for_blocked_resolver(provider_http, monkeypatch, schema):
    monkeypatch.setattr(settings, "LLM_TOTAL_TIMEOUT_SECONDS", 0.7)
    monkeypatch.setattr(settings, "LLM_ATTEMPT_TIMEOUT_SECONDS", 10)
    release = Event()

    async def delayed(*_):
        # getaddrinfo also uses a blocking executor operation that cancellation
        # cannot stop once it has started.
        await asyncio.to_thread(release.wait, 5)
        return text_reply("Reply after deadline")

    provider_http.respond.side_effect = delayed
    started = perf_counter()
    try:
        with pytest.raises(llm.GenerationUnavailable):
            llm.generate(PROMPT, schema, provider=llm.get_llm, allow_plain=schema is QA)
        assert perf_counter() - started < 2.5
        assert attempts(provider_http) == [(PRIMARY, True, 0)]
        [call] = provider_http.calls
        assert all(0 < timeout <= 0.7 for timeout in call.timeout.values())
    finally:
        release.set()


def test_malformed_message_fields_follow_output_fallback(provider_http):
    def reply(request, body):
        if "tools" in body:
            return text_reply({"malformed": True})
        return success(request, body)

    provider_http.respond.side_effect = reply
    assert chat_service._invoke_with_fallback(PROMPT) == ("Plain answer.", "", [], False, [], RESPONDING)
    assert attempts(provider_http) == [(PRIMARY, True, 0), (PRIMARY, False, 0)]


def test_redirect_never_transmits_second_request(provider_http):
    provider_http.respond.side_effect = lambda *_: httpx.Response(307, headers={"Location": BASE_URL + "/elsewhere"})
    assert chat_service._invoke_with_fallback(PROMPT)[0] is None
    assert attempts(provider_http) == [(PRIMARY, True, 0), (BACKUP, True, 0)]


@pytest.mark.parametrize("response_kind", ["no tool", "invalid JSON with quota", "blank structured answer"])
def test_qa_tries_same_model_as_plain_text(provider_http, response_kind):
    def reply(request, body):
        if "tools" not in body:
            return success(request, body)
        if response_kind == "no tool":
            return text_reply("No tool")
        arguments = '{"quota": invalid}' if response_kind == "invalid JSON with quota" else '{"answer":" ","reasoning":""}'
        return tool_reply(tool_arguments(QA.__name__, arguments))

    provider_http.respond.side_effect = reply
    assert chat_service._invoke_with_fallback(PROMPT) == ("Plain answer.", "", [], False, [], RESPONDING)
    assert attempts(provider_http) == [(PRIMARY, True, 0), (PRIMARY, False, 0)]


def test_qa_moves_to_backup_after_blank_plain_response(provider_http):
    def reply(request, body):
        if body["model"] == PRIMARY:
            return text_reply("   ")
        return success(request, body)

    provider_http.respond.side_effect = reply
    assert chat_service._invoke_with_fallback(PROMPT)[-1] == RESPONDING
    assert attempts(provider_http) == [(PRIMARY, True, 0), (PRIMARY, False, 0), (BACKUP, True, 0)]


@pytest.mark.parametrize("fence", ["", "```JSON", "``` json", "```"])
@pytest.mark.parametrize("plain_fallback", [False, True])
def test_qa_decodes_content_envelopes_without_exposing_json(provider_http, fence, plain_fallback):
    payload = json.dumps({"answer": "Could you clarify which document?", "has_supported_answer": False,
                          "follow_up_questions": ["Which section should we review?"]}, indent=2)
    content = f"{fence}\r\n{payload}\r\n```" if fence else payload

    def reply(_request, body):
        return text_reply("No tool was returned." if plain_fallback and "tools" in body else content)

    provider_http.respond.side_effect = reply
    assert chat_service._invoke_with_fallback(PROMPT) == ("Could you clarify which document?", "", [], False, [], RESPONDING)
    assert attempts(provider_http) == ([(PRIMARY, True, 0), (PRIMARY, False, 0)] if plain_fallback else [(PRIMARY, True, 0)])


@pytest.mark.parametrize("content", [
    '{"answer":"Which passage?", "has_supported_answer":',
    '{"answer":"Which passage?", "has_supported_answer":false, "has_supported_answer":true}',
    '{"answer":{"unexpected":"shape"}, "has_supported_answer":true}',
    'Here is the response:\n{"answer":"Which passage?","has_supported_answer":false}',
    '```json\n{unfinished\n```',
])
def test_malformed_envelopes_never_become_plain_answers(provider_http, content):
    provider_http.respond.side_effect = lambda *_: text_reply(content)
    assert chat_service._invoke_with_fallback(PROMPT) == (None, "", [], False, [], "")


def test_tool_answer_markdown_with_json_example_is_preserved(provider_http):
    answer = 'The documented response is:\n\n```json\n{"answer":"Stored example","has_supported_answer":false}\n```'
    provider_http.respond.side_effect = lambda *_: tool_reply(tool_arguments(QA.__name__, json.dumps({
        "answer": answer, "has_supported_answer": True,
    })))
    assert chat_service._invoke_with_fallback(PROMPT) == (answer, "", [], True, [], RESPONDING)


def test_comparison_advances_after_missing_tool(provider_http):
    def reply(request, body):
        return text_reply(None) if body["model"] == PRIMARY else success(request, body)

    provider_http.respond.side_effect = reply
    assert comparison_service._llm_structured_call(PROMPT, COMPARISON)[0].sources == ["alpha.pdf", "beta.pdf"]
    assert attempts(provider_http) == [(PRIMARY, True, 0), (BACKUP, True, 0)]


@pytest.mark.parametrize("arguments", ['{"quota": invalid}', "{}"])
def test_comparison_parse_exhaustion_is_classified(provider_http, arguments):
    provider_http.respond.side_effect = lambda *_: tool_reply(tool_arguments(COMPARISON.__name__, arguments))
    with pytest.raises(llm.GenerationUnavailable):
        comparison_service._llm_structured_call(PROMPT, COMPARISON)
    assert attempts(provider_http) == [(PRIMARY, True, 0), (BACKUP, True, 0)]


@pytest.mark.parametrize(("question", "schema", "logged_model"), [
    ("What do the notes explain?", QA, RESPONDING),
    ("Compare alpha.pdf and beta.pdf.", COMPARISON, RESPONDING),
    ("Which PDF should I read?", RECOMMENDATION, RESPONDING),
    ("What do the notes explain?", None, ""),
])
def test_chat_prompt_boundaries_and_model_attribution(provider_http, monkeypatch, question, schema, logged_model):
    user_id, collection_id, session_id = uuid4(), uuid4(), uuid4()
    filenames = ["alpha.pdf", "beta.pdf"]
    citations = [
        {"document_id": str(uuid4()), "document_name": name, "page_number": 1, "chunk_index": 0,
         "chunk_text": f"evidence-from-{name}", "score": 0.8}
        for name in filenames
    ] if schema else []
    monkeypatch.setattr(chat_service.collection_service, "get_owned_collection", Mock())
    monkeypatch.setattr(chat_service, "get_owned_session", Mock(return_value=SimpleNamespace(
        id=session_id, collection_id=collection_id, user_id=user_id,
    )))
    monkeypatch.setattr(chat_service.chat_repository, "list_recent_user_messages", Mock(return_value=["user-history-marker"]))
    transcript = Mock(return_value=[SimpleNamespace(role=chat_service.MessageRole.assistant, content="old-assistant-marker")])
    monkeypatch.setattr(chat_service.chat_repository, "list_messages_by_session", transcript)
    monkeypatch.setattr(chat_service.chat_repository, "create_message", Mock(return_value=SimpleNamespace(id=uuid4())))
    monkeypatch.setattr(chat_service.document_repository, "list_by_collection", Mock(return_value=[
        SimpleNamespace(filename=name, status=chat_service.DocumentStatus.ready) for name in filenames
    ]))
    monkeypatch.setattr(chat_service.retrieval_service, "retrieve", Mock(return_value=[]))
    monkeypatch.setattr(chat_service.retrieval_service, "build_citations", Mock(return_value=citations))
    query_log = Mock()
    monkeypatch.setattr(chat_service.query_log_repository, "create", query_log)

    def reply(request, body):
        return error(429, message="quota") if body["model"] == PRIMARY else success(request, body)

    provider_http.respond.side_effect = reply
    db = object()
    chat_service.send_message(db, user_id, collection_id, question, session_id)

    assert query_log.call_args.args == (db,)
    assert query_log.call_args.kwargs["llm_model"] == logged_model
    transcript.assert_not_called()
    if not schema:
        assert not provider_http.calls
        return
    assert attempts(provider_http) == [(PRIMARY, True, 0), (BACKUP, True, 0)]
    for call in provider_http.calls:
        assert call.body["tool_choice"]["function"]["name"] == schema.__name__
        [message] = call.body["messages"]
        assert message["role"] == "user"
        assert all(marker in message["content"] for marker in (
            question, "evidence-from-alpha.pdf", "evidence-from-beta.pdf",
        ))
        assert "old-assistant-marker" not in message["content"]
        if schema is QA:
            assert "user-history-marker" not in message["content"]
            assert "[S1] [Page 1, alpha.pdf]" in message["content"]
            assert "[S2] [Page 1, beta.pdf]" in message["content"]
        else:
            assert "user-history-marker" in message["content"]
    assert len({call.body["messages"][0]["content"] for call in provider_http.calls}) == 1
