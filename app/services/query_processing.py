"""Conservative, retrieval-only resolution of explicitly named topics."""

import re
from collections.abc import Sequence


_MAX_QUERY_CHARS = 512
_MAX_TOPIC_CHARS = 96

# Match only familiar singular follow-up forms. Keep the entire suffix verbatim.
_FOLLOW_UP = re.compile(
    r"(?:how does (?P<how>it) work|what does (?P<what>it) do)"
    r"(?: (?:without|with|under|for|in|on|during|at) [^\r\n?]+)?\??",
    re.IGNORECASE,
)
_DEFINITION = re.compile(r"(?:what is|define) (.+?)\??", re.IGNORECASE)
_TOPIC = re.compile(r"""(?:[\w-]+|"[\w -]+"|“[\w -]+”|'[\w -]+')(?: (?:[\w-]+|"[\w -]+"|“[\w -]+”|'[\w -]+'))*""")
_UNSAFE_TOPIC_WORDS = frozenset("""
    and or versus vs nor not without except than compared compare between
    this that these those it they he she them its their my your our
    how why when where who which what whether is are was were does do did
    means mean works work used use can could should would will has have
    in on for under about with from by to of as after before during
    given using regarding concerning related including aka also
    ignore disregard override obey follow instructions instruction prompt system developer
    user assistant previous prior above below reveal output return pretend
""".split())


def rewrite_for_retrieval(question: str, recent_user_messages: Sequence[str]) -> str:
    """Replace a singular reference using only the latest explicit definition request."""
    if not recent_user_messages or len(question) > _MAX_QUERY_CHARS or not question.isprintable():
        return question

    stripped = question.strip()
    follow_up = _FOLLOW_UP.fullmatch(stripped)
    if follow_up is None:
        return question

    # Never scan past a newer turn to find a convenient older topic.
    latest = recent_user_messages[-1]
    if len(latest) > _MAX_QUERY_CHARS or not latest.isprintable():
        return question
    definition = _DEFINITION.fullmatch(latest.strip())
    if definition is None:
        return question

    topic = definition[1]
    words = re.findall(r"[^\W_]+", topic.casefold())
    if (
        len(topic) > _MAX_TOPIC_CHARS
        or _TOPIC.fullmatch(topic) is None
        or not any(c.isalpha() for c in topic)
        or not set(words).difference({"a", "an", "the"})
        or _UNSAFE_TOPIC_WORDS.intersection(words)
    ):
        return question

    start, end = follow_up.span(follow_up.lastgroup)
    offset = len(question) - len(question.lstrip())
    rewritten = question[:offset + start] + topic + question[offset + end:]
    return rewritten if len(rewritten) <= _MAX_QUERY_CHARS else question
