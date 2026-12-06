"""Keep QA follow-up suggestions separate from answer Markdown."""

import re


_HEADING = re.compile(
    r" {0,3}(?:#{1,6}[ \t]+follow[- ]up questions:?(?:[ \t]+#+)?"
    r"|\*\*follow[- ]up questions:?\*\*:?)\s*",
    re.IGNORECASE,
)
_ITEM = re.compile(r" {0,3}[0-9]{1,2}[.)][ \t]+([^\n]+\?)\s*")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def separate_follow_up_section(answer: str) -> tuple[str, list[str]]:
    """Recover only a named, terminal numbered list containing one to three questions."""
    lines = answer.splitlines(keepends=True)
    fence = ""
    heading = None
    for index, line in enumerate(lines):
        marker = _FENCE.fullmatch(line.rstrip("\r\n"))
        if marker:
            run, info = marker.groups()
            if not fence:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not info.strip():
                fence = ""
        elif not fence and _HEADING.fullmatch(line):
            heading = index

    if heading is None:
        return answer, []
    body = "".join(lines[:heading]).rstrip()
    tail = [line for line in lines[heading + 1:] if line.strip()]
    if not body or not 1 <= len(tail) <= 3:
        return answer, []
    items = [_ITEM.fullmatch(line) for line in tail]
    if not all(items):
        return answer, []
    return body, [item[1] for item in items if item is not None]


def _question_key(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!?").rstrip()


def questions_already_in_answer(answer: str) -> list[str]:
    return [match[1] for line in answer.splitlines() if (match := _ITEM.fullmatch(line))]


def unique_questions(raw: list[str], *, exclude: list[str] | None = None) -> list[str]:
    seen = {_question_key(text) for text in exclude or []}
    result = []
    for item in raw:
        question = item.strip()
        key = _question_key(question)
        if not key or not question.endswith("?") or len(question.splitlines()) != 1 or key in seen:
            continue
        seen.add(key)
        result.append(question)
    return result
