"""Explicit acronym definitions derived from a bounded BM25 corpus snapshot."""

import re
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID


_ACRONYM = re.compile(r"[A-Z]{2,8}")
_WORD = r"[A-Za-z]{2,24}"
_LONG_FORM = re.compile(rf"{_WORD}(?: {_WORD}){{1,7}}")
_PARENS = re.compile(r"\(([^()\r\n]{2,199})\)")
_LEFT = re.compile(rf"(?<![\w-]){_WORD}(?: {_WORD}){{0,7}}$")
# Skip all quoted text. Apostrophes within words are handled as part of the word.
_QUERY_TOKEN = re.compile(r'''"[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']*'|[\w]+(?:['’-][\w]+)*''')
_MAX_CHUNKS = 2_048
_MAX_CHARS = 2_000_000
_MAX_SOURCE_IDS = 64

Definitions = dict[str, dict[str, set[UUID]]]


@dataclass(frozen=True)
class Expansion:
    start: int
    end: int
    full_form: str | None
    definitions: Definitions

    @property
    def source_ids(self) -> set[UUID]:
        return {source for forms in self.definitions.values() for sources in forms.values() for source in sources}

    def resolve(self, query: str, ready_ids) -> tuple[str | None, str | None]:
        eligible = [
            (acronym, form)
            for acronym, forms in self.definitions.items()
            for form, sources in forms.items()
            if any(source in ready_ids for source in sources)
        ]
        if len(eligible) != 1:
            return None, "ambiguous_definition" if eligible else "no_eligible_definition"
        acronym, form = eligible[0]
        if self.full_form is not None and form != self.full_form:
            return None, "no_eligible_definition"
        replacement = form if self.full_form is None else acronym
        expanded = query[:self.start] + replacement + query[self.end:]
        if " ".join(expanded.casefold().split()) == " ".join(query.casefold().split()):
            return None, "duplicate_query"
        return (expanded, None) if len(expanded) <= 512 else (None, "query_limit")


@dataclass(frozen=True)
class Terminology:
    definitions: Definitions
    acronyms_by_form: dict[str, set[str]]

    def match(self, query: str) -> tuple[list[Expansion], str | None]:
        if len(query) > 512 or not query.isprintable():
            return [], "query_limit"
        # Unbalanced quotes make it unsafe to determine the intended search span.
        if (
            query.count('"') % 2
            or query.count("“") != query.count("”")
            or query.count("‘") > query.count("’")
            or len(re.findall(r"(?<!\w)'|'(?!\w)", query)) % 2
        ):
            return [], "unbalanced_quote"
        tokens = list(_QUERY_TOKEN.finditer(query))
        matches = []
        for index, token in enumerate(tokens):
            word = token[0]
            if word in self.definitions:
                matches.append(Expansion(*token.span(), None, {word: self.definitions[word]}))
            if not word.isalpha():
                continue
            for last in tokens[index + 1:index + 8]:
                phrase = query[token.start():last.end()].casefold()
                if not _LONG_FORM.fullmatch(phrase):
                    break
                acronyms = self.acronyms_by_form.get(phrase)
                if acronyms:
                    matches.append(Expansion(
                        token.start(), last.end(), phrase,
                        {key: self.definitions[key] for key in acronyms},
                    ))
        if not matches:
            return [], "no_term_match"
        if len(set().union(*(match.source_ids for match in matches))) > _MAX_SOURCE_IDS:
            return [], "source_limit"
        return matches, None


def _definitions(text: str):
    for match in _PARENS.finditer(text):
        inner = match[1]
        if _ACRONYM.fullmatch(inner):
            acronym = inner
            left = _LEFT.search(text[max(0, match.start() - 202):match.start()].rstrip(" "))
            if left is None:
                continue
            words = left[0].split()[-len(acronym):]
        elif _LONG_FORM.fullmatch(inner):
            before = re.search(r"\b([A-Z]{2,8}) *$", text[max(0, match.start() - 12):match.start()])
            if before is None:
                continue
            acronym = before[1]
            words = inner.split()
        else:
            continue
        if "".join(word[0].upper() for word in words) == acronym:
            yield acronym, " ".join(words).casefold()


def build_terminology(corpus: list[str], ids: list[str], metadata: list[dict]) -> Terminology | None:
    # Skip the entire snapshot at the limit to avoid hiding competing definitions.
    if len(corpus) > _MAX_CHUNKS or sum(map(len, corpus)) > _MAX_CHARS:
        return None
    definitions = defaultdict(lambda: defaultdict(set))
    reverse = defaultdict(set)
    for text, chunk_id, meta in zip(corpus, ids, metadata):
        document_id, page, index = (meta.get(key) for key in ("document_id", "page_number", "chunk_index"))
        try:
            source = UUID(document_id)
        except (AttributeError, ValueError, TypeError):
            continue
        if chunk_id != f"{source}_p{page}_c{index}" or type(page) is not int or type(index) is not int or page < 1 or index < 0:
            continue
        for acronym, form in _definitions(text):
            definitions[acronym][form].add(source)
            reverse[form].add(acronym)
    return Terminology(dict(definitions), dict(reverse))
