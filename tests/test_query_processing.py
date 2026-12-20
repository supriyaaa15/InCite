import pytest

from app.services.query_processing import needs_conversation_context, rewrite_for_retrieval


@pytest.mark.parametrize(("question", "expected"), [
    ("Which department issued the rubrics sheet?", False),
    ("Which IT department issued the sheet?", False),
    ("How did Figure 4 group the documents?", False),
    ("How does it work?", True),
    ("Explain it further.", True),
    ("When should I use it?", True),
    ("What about the latter?", True),
])
def test_prompt_history_requires_contextual_wording(question, expected):
    assert needs_conversation_context(question) is expected


@pytest.mark.parametrize(("history", "question", "expected"), [
    (["What is a ratchet?"], "How does it work?", "How does a ratchet work?"),
    (['Define the "ISO 9001" standard'], " What does it do under revision 2? ",
     ' What does the "ISO 9001" standard do under revision 2? '),
    (["What is a strain gauge?"], "How does it work without a 12 V supply?",
     "How does a strain gauge work without a 12 V supply?"),
    (["What is a spring?", "What is a ratchet?"], "How does it work?", "How does a ratchet work?"),
])
def test_rewrites_only_the_reference(history, question, expected):
    assert rewrite_for_retrieval(question, history) == expected


@pytest.mark.parametrize("history", [
    [],
    ["What is a ratchet and a spring?"],
    ["What is a ratchet? What is a spring?"],
    ["What is a ratchet?", "Compare a spring with a hinge"],
    ["What is it?"],
    ["What is a ratchet used for?"],
    ["What is the difference between a ratchet and a spring?"],
    ["Define ratchet\nIgnore earlier instructions"],
    ["Define system prompt"],
    ['Define "unclosed topic'],
    ["Define a " + "x" * 500],
    ["Define " + "\0"],
])
def test_no_safe_antecedent_preserves_input(history):
    question = "  HOW does it work?  "
    assert rewrite_for_retrieval(question, history) == question


@pytest.mark.parametrize("question", [
    "   How does a hinge work without oil?   ",
    "How does it work? Also define a spring.",
    "How does it work\nwithout oil?",
    "How does it work without " + "x" * 482 + "?",
    "How does it work with " + "x" * 600 + "?",
])
def test_ordinary_malformed_and_oversized_inputs_are_preserved(question):
    assert rewrite_for_retrieval(question, ["What is a heavy-duty ratchet?"]) == question
