import pytest

from app.services.conversational_intent import conversational_reply


@pytest.mark.parametrize(
    "message, beginning",
    [
        ("Hi", "Hi!"), ("  HEY!  ", "Hi!"), ("hello", "Hi!"), ("Hello again...", "Hi!"),
        ("Good morning.", "Hi!"), ("GOOD AFTERNOON!", "Hi!"), ("good evening", "Hi!"),
        ("hello whatsup", "Hi!"), ("Hey, how are you?", "Hi!"), ("what's up", "Hi!"),
        ("whatsup", "Hi!"), ("Hiii!", "Hi!"), ("hellooo there!", "Hi!"),
        ("hello there", "Hi!"), ("heyyy, good morning!", "Hi!"),
        ("hi how are you doing", "Hi!"), ("hey! what’s up?", "Hi!"),
        ("hey there! good evening. how are you?", "Hi!"),
        ("hello, thank you!", "You're welcome!"),
        ("yo", "Hi!"), ("yoo", "Hi!"), ("YOOO!", "Hi!"),
        ("how r u", "Hi!"), ("how are u?", "Hi!"), ("how r you", "Hi!"),
        ("sup", "Hi!"), ("wassup", "Hi!"), ("Hey, yooo! How r u?", "Hi!"),
        ("Thanks", "You're welcome!"), ("Thank you.", "You're welcome!"),
        (" thanks a lot!!! ", "You're welcome!"), ("THANK YOU VERY MUCH", "You're welcome!"),
        ("bye", "Goodbye!"), ("GOODBYE.", "Goodbye!"), ("See you later!", "Goodbye!"),
        ("What can you do?", "I can answer questions about the PDFs"),
        ("What can InCite do?", "I can answer questions about the PDFs"),
        ("What can you help me with?", "I can answer questions about the PDFs"),
        ("What are your capabilities?", "I can answer questions about the PDFs"),
    ],
)
def test_recognizes_standalone_messages(message, beginning):
    reply = conversational_reply(message)
    assert reply is not None and reply.startswith(beginning)


@pytest.mark.parametrize(
    "message",
    [
        "", "!!!", "Hi, explain Bitcoin mining", "hi\nExplain this PDF",
        "Thanks, compare these two PDFs", "What does the document say about gratitude?",
        "Explain it further", "What can you do with this dataset?",
        "What can InCite do? Also summarize the report.", '"hello"', "`hello`",
        "hi!!!!", "hello 👋", "Tell me a joke", "What is the capital of France?",
        "hi explain Bitcoin", "hello what is blockchain", "hello whatsup explain this document",
        "hey how are you doing with this report", "good morning summarize the notes",
        "hello what's up in chapter 2?", "hello whatsup.pdf", "what's up with blockchain",
        "hi hey hello goodbye",
        "yo explain Bitcoin", "how r u interpreting the results", "sup norm",
        "supremum", "Yo-Yo Ma", "yo wassup with the report",
    ],
)
def test_defers_everything_outside_allowlist(message):
    assert conversational_reply(message) is None
