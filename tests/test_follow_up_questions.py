from unittest.mock import Mock

import pytest

from app.services import chat_service
from app.services.follow_up_questions import separate_follow_up_section


ANSWER = "The paper describes a repeatable field survey."
WITH_LIST = ANSWER + "\n\n### Follow-up questions\n1. Which sites were surveyed?\n2. What was recorded?"


@pytest.mark.parametrize(
    "answer",
    [
        ANSWER + "\n\n1. Mark each site.\n2. Measure tide height.",
        WITH_LIST + "\n\n### Limitations\nThe report uses a small sample.",
        ANSWER + "\n\n## Follow-up questions\n1. Which sites were surveyed?\n   Add the location to the record.",
        ANSWER + "\n\n> ## Follow-up questions\n> 1. Which sites were surveyed?",
        ANSWER + "\n\n```markdown\n### Follow-up questions\n1. Which sites were surveyed?",
        "### Follow-up questions\n1. Which sites were surveyed?",
    ],
)
def test_keeps_ordinary_lists_and_ambiguous_markdown_unchanged(answer):
    assert separate_follow_up_section(answer) == (answer, [])


def test_recovers_only_a_recognizable_trailing_list():
    answer = ANSWER + "\n\n### Method\n\n| Field | Value |\n| --- | --- |\n| Sites | Three |"
    embedded = answer + "\n\n**Follow-up questions:**\n1. Which sites were surveyed?\n\n2. What was recorded?"
    assert separate_follow_up_section(embedded) == (
        answer, ["Which sites were surveyed?", "What was recorded?"],
    )


def mocked_response(monkeypatch, **payload):
    provider = Mock()
    provider.generate_structured.side_effect = lambda _, schema: schema.model_validate({
        "answer": WITH_LIST, "reasoning": "Pages were inspected.", "has_supported_answer": True, **payload,
    })
    monkeypatch.setattr(chat_service, "get_llm", lambda _: provider)
    return provider


def test_promotes_embedded_questions_and_deduplicates_structured_suggestions(monkeypatch):
    provider = mocked_response(monkeypatch, follow_up_questions=[" which sites were surveyed? ", None, 5])
    answer, _, followups, supported, _ = chat_service._invoke_with_fallback("Synthetic request")[:5]
    assert supported and answer == ANSWER
    assert followups == ["which sites were surveyed?", "What was recorded?"]
    provider.generate_text.assert_not_called()


def test_keeps_ambiguous_answer_section_and_suppresses_repeated_suggestions(monkeypatch):
    original = WITH_LIST + "\n\n### Limitations\nThe report uses a small sample."
    mocked_response(monkeypatch, answer=original, follow_up_questions=["What was recorded?", "How long was the survey?"])
    answer, _, followups, supported, _ = chat_service._invoke_with_fallback("Synthetic request")[:5]
    assert supported and answer == original
    assert followups == ["How long was the survey?"]


@pytest.mark.parametrize("bad_field", [{}, {"follow_up_questions": None}, {"follow_up_questions": "not a list"}])
def test_missing_or_malformed_suggestion_field_does_not_discard_a_valid_answer(monkeypatch, bad_field):
    provider = mocked_response(monkeypatch, **bad_field)
    answer, _, followups, supported, _ = chat_service._invoke_with_fallback("Synthetic request")[:5]
    assert supported and answer == ANSWER and len(followups) == 2
    provider.generate_text.assert_not_called()


@pytest.mark.parametrize("support", [False, None, "true"])
def test_withholds_suggestions_without_explicit_support(monkeypatch, support):
    refusal = "The supplied evidence does not establish that."
    provider = mocked_response(
        monkeypatch, answer=WITH_LIST.replace(ANSWER, refusal),
        has_supported_answer=support, follow_up_questions=["What was recorded?"],
    )
    assert chat_service._invoke_with_fallback("Synthetic request")[:5] == (refusal, "Pages were inspected.", [], False, [])
    provider.generate_text.assert_not_called()


def test_plain_fallback_removes_a_recognizable_list_without_promoting_it(monkeypatch):
    provider = Mock()
    provider.generate_structured.return_value = None
    provider.generate_text.return_value = WITH_LIST
    monkeypatch.setattr(chat_service, "get_llm", lambda _: provider)
    assert chat_service._invoke_with_fallback("Synthetic request")[:5] == (ANSWER, "", [], False, [])
    provider.generate_text.assert_called_once()
