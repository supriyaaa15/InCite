"""Fixed replies for standalone conversational messages in a research workspace."""

import re


_REPLIES = {
    "Hi! What would you like to explore in this collection?": (
        "hi", "hey", "hello", "hello again", "hi there", "hey there", "hello there",
        "good morning", "good afternoon", "good evening",
        "yo", "sup", "wassup", "what's up", "whats up", "whatsup",
        "how are you", "how are you doing", "how r u", "how are u", "how r you",
        "how's it going", "hows it going",
    ),
    "You're welcome!": ("thanks", "thank you", "thanks a lot", "thank you very much"),
    "Goodbye!": ("bye", "goodbye", "see you", "see you later"),
    "I can answer questions about the PDFs in this collection, compare them, "
    "and recommend which document to read. Retrieved sources can include page references and excerpts.": (
        "what can you do", "what can incite do", "what can you help me with", "what are your capabilities",
    ),
}
_REPLY_BY_PHRASE = {phrase: reply for reply, phrases in _REPLIES.items() for phrase in phrases}
_STRETCHED_GREETINGS = tuple((re.compile(pattern), word) for pattern, word in (
    (r"h+i+", "hi"), (r"h+e+y+", "hey"), (r"h+e+l{2,}o+", "hello"), (r"yo+", "yo"),
))
_MAX_PHRASE_WORDS = max(len(phrase.split()) for phrase in _REPLY_BY_PHRASE)


def _normalize_greeting(word: str) -> str:
    return next((short for pattern, short in _STRETCHED_GREETINGS if pattern.fullmatch(word)), word)


def conversational_reply(message: str) -> str | None:
    normalized = message.strip().casefold().replace("’", "'")
    if len(normalized) > 160 or "\n" in normalized or "\r" in normalized or re.search(r"[.!?]{4,}", normalized):
        return None
    words = [_normalize_greeting(word) for word in re.split(r"[ \t,.!?]+", normalized.strip(" \t,.!?"))]

    # A message can contain up to three known phrases. Track reachable word
    # boundaries so a recognized opening can never hide an unknown suffix.
    boundaries = {0}
    for _ in range(3):
        next_boundaries = set()
        for start in sorted(boundaries):
            for end in range(min(len(words), start + _MAX_PHRASE_WORDS), start, -1):
                reply = _REPLY_BY_PHRASE.get(" ".join(words[start:end]))
                if reply is None:
                    continue
                if end == len(words):
                    return reply
                next_boundaries.add(end)
        boundaries = next_boundaries
    return None
