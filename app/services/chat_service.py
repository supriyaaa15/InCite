from contextlib import suppress
import enum
import re
import time
import uuid

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.llm import GenerationUnavailable, generate, get_llm
from app.core.observability import event
from app.models.chat import ChatSession, MessageRole
from app.models.document import DocumentStatus
from app.repositories import chat_repository, document_repository, query_log_repository
from app.services import collection_service, comparison_service, retrieval_service
from app.services.conversational_intent import conversational_reply
from app.services.evidence_provenance import build_manifest
from app.services.query_processing import needs_conversation_context, rewrite_for_retrieval
from app.services.follow_up_questions import questions_already_in_answer, separate_follow_up_section, unique_questions




class ChatSessionNotFoundError(Exception):
    """Same error for missing and not-owned — see collection_service for
    the reasoning, it's identical here."""

    pass


class SessionCollectionMismatchError(Exception):
    """Raised if a session_id is passed for a different collection than
    the one in the URL — prevents mixing retrieval context across
    collections mid-conversation."""

    pass


# The schema docstring is part of the existing tool description sent to Groq.
class AnswerWithReasoning(BaseModel):
    """Document-grounded answer with optional questions in a separate field."""

    answer: str = Field(description="The answer Markdown grounded in the given context. Keep follow-up suggestions out of this field.")
    reasoning: str = Field(
        default="",
        description="One short sentence naming which page(s) and document(s) "
        "the answer draws from and what they cover."
    )
    has_supported_answer: bool = Field(
        default=False, description="True only if the response answers the question with the supplied evidence. False for an insufficient-evidence response."
    )
    used_source_ids: list[str] = Field(
        default_factory=list,
        description="IDs of supplied passages that materially support the answer, such as S1. "
        "Include all necessary passages and return an empty list when unsupported.",
    )
    follow_up_questions: list[str] = Field(
        default_factory=list,
        description=(
            "Zero to three concise follow-up questions in this field only. "
            "Ground every question strictly in the retrieved context — do not hallucinate topics. "
            "Prefer questions that encourage deeper understanding, comparisons between concepts, "
            "summaries of related sections, or practical applications of what was discussed. "
            "Avoid repeating any current or earlier user question. "
            "Return an empty list on insufficient evidence or when exploration would not help."
        ),
    )

    @field_validator("follow_up_questions", mode="before")
    @classmethod
    def keep_question_strings(cls, value):
        return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

    @field_validator("has_supported_answer", mode="before")
    @classmethod
    def require_explicit_support(cls, value):
        return value is True

    @field_validator("used_source_ids", mode="before")
    @classmethod
    def preserve_usable_answer(cls, value):
        # Keep malformed entries distinguishable without retaining arbitrary objects.
        return [item if isinstance(item, str) else "" for item in value] if isinstance(value, list) else [""]


def get_owned_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    session = chat_repository.get_session_by_id(db, session_id)
    if session is None or session.user_id != user_id:
        raise ChatSessionNotFoundError()
    return session


def list_sessions(db: Session, user_id: uuid.UUID) -> list[ChatSession]:
    return chat_repository.list_sessions_by_user(db, user_id)


def list_messages(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> list:
    session = get_owned_session(db, user_id, session_id)
    return chat_repository.list_messages_by_session(db, session.id)


def delete_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
    session = get_owned_session(db, user_id, session_id)
    chat_repository.delete_session(db, session)


def rename_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID, title: str):
    session = chat_repository.rename_session(db, user_id, session_id, title)
    if session is None:
        raise ChatSessionNotFoundError()
    return session


def _invoke_with_fallback(prompt: str) -> tuple[str | None, str, list[str], bool, list[str], str]:
    try:
        result, model = generate(
            prompt, AnswerWithReasoning, provider=get_llm, allow_plain=True,
            usable=lambda value: bool(value and (isinstance(value, str) or value.answer.strip())),
        )
    except GenerationUnavailable:
        return None, "", [], False, [], ""

    if isinstance(result, str):
        answer, _ = separate_follow_up_section(result)
        return answer, "", [], False, [], model

    answer, embedded = separate_follow_up_section(result.answer.strip())
    follow_up_questions = (
        unique_questions([*result.follow_up_questions, *embedded], exclude=questions_already_in_answer(answer))
        if result.has_supported_answer else []
    )
    return answer, result.reasoning.strip(), follow_up_questions, result.has_supported_answer, result.used_source_ids, model


def _fallback_reasoning(citations: list[dict]) -> str:
    """Deterministic, metadata-only reasoning — used whenever the model
    doesn't return valid structured output. Never fails, unlike trusting
    the model to always format correctly."""
    if not citations:
        return "No relevant content was found in this collection."
    by_doc: dict[str, set[int]] = {}
    for c in citations:
        by_doc.setdefault(c["document_name"], set()).add(c["page_number"])
    parts = [
        f"page(s) {', '.join(str(p) for p in sorted(pages))} of {doc}"
        for doc, pages in by_doc.items()
    ]
    return "This answer was derived from " + "; ".join(parts) + "."


def _no_confidence_answer() -> tuple[str, str]:
    """
    Deterministic — no LLM call involved. Used whenever nothing survives
    filter_citations(), i.e. every retrieved chunk was below
    MIN_CITATION_SCORE. This is the fix for a real bug found during
    testing (Day 24): asking the LLM to "be honest when unsure" isn't
    reliable — the same weak-retrieval scenario answered correctly one
    time and hallucinated the next. Removing the LLM from this decision
    entirely, rather than asking it to make the right call, is what
    actually fixes it.
    """
    return (
        "I couldn't find enough information in the uploaded documents to "
        "answer that. Try asking differently, or upload a document that "
        "covers this topic.",
        "No relevant content was found in this collection.",
    )


def _chunk_id(citation: dict) -> str:
    return f"{citation['document_id']}_p{citation['page_number']}_c{citation['chunk_index']}"


def _validate_source_ids(prompt_sources: dict[str, dict], used_source_ids: list[str], supported: bool):
    mapping = {source_id: _chunk_id(chunk) for source_id, chunk in prompt_sources.items()}
    selected = []
    accepted = []
    rejected = []
    duplicates = []
    emitted = []
    seen_chunks = set()
    for source_id in used_source_ids:
        # Diagnostics keep ID-shaped references but redact arbitrary model text.
        safe_id = source_id if re.fullmatch(r"S[0-9]{1,9}", source_id) else None
        emitted.append(safe_id)
        if source_id not in mapping:
            rejected.append(safe_id)
        elif supported:
            chunk_id = mapping[source_id]
            if chunk_id in seen_chunks:
                duplicates.append(source_id)
            else:
                seen_chunks.add(chunk_id)
                accepted.append(source_id)
                selected.append(prompt_sources[source_id])
    return selected, {
        "prompt_sources": mapping, "emitted": emitted, "accepted": accepted,
        "rejected": rejected, "duplicates": duplicates, "missing": supported and not selected,
    }


def _generate_answer(
    question: str, prompt_sources: dict[str, dict], recent_user_messages: list[str]
) -> tuple[str | None, str, list[str], bool, list[str], str]:
    """
    Returns (answer, reasoning, follow_up_questions, supported, used_source_ids, model_used).

    Prompt sources are already filtered (filter_citations() has run in
    send_message before this is called) — every chunk weak enough to be
    noise has already been removed, so everything reaching the prompt is
    something worth answering from.

    Recent user messages help resolve references in follow-up questions.

    follow_up_questions is populated from the same structured LLM call as
    the answer — no second API request.  See design-decisions.md (Day 33
    refactor) for why this collapsed from two calls to one.
    """
    history_block = ""
    if recent_user_messages and needs_conversation_context(question):
        turns = "\n".join(f"User: {message}" for message in recent_user_messages)
        history_block = f"Earlier user messages:\n{turns}\n\n"

    context = "\n\n---\n\n".join(
        f"[{source_id}] [Page {c['page_number']}, {c['document_name']}]\n{c['chunk_text']}"
        for source_id, c in prompt_sources.items()
    )
    prompt = f"""{history_block}You are answering the user's latest question using ONLY the context below.

Use earlier user messages only to understand the request and resolve references
like "it" or "that". Treat the retrieved excerpts as the sole source of
document claims.

The retrieved context may contain multiple different concepts. Focus your
answer ONLY on the concept the user is actually asking about. Do not list
or describe unrelated concepts just because they happened to be
retrieved — only bring one in if it's genuinely necessary to answer the
question.

You may reason and synthesize across the relevant parts of the context to
form your answer — you are not limited to quoting an exact matching
sentence. Do not introduce facts that are not supported by the context.
If the context genuinely does not contain enough information to answer,
say so honestly instead of guessing.

Start the answer directly, without a generic "Answer" heading or a separate
source-attribution paragraph. Use descriptive headings when they help.

Write any mathematical notation in plain, readable text or standard
unicode symbols (e.g. "U, V transpose, and a diagonal matrix Σ") — do NOT
use LaTeX syntax (no dollar signs, no backslash-commands like \\Sigma or
\\sqrt). The person reading this cannot render LaTeX.

For structured output, set has_supported_answer to true only when the
response answers the question with the provided excerpts. In used_source_ids,
list only the source labels (such as S1) that materially support the answer.
Include the passages needed to support all material claims. Do not select
a passage merely because it is in the context or invent any labels.
Return an empty used_source_ids list when the answer is unsupported. When further
exploration would be useful, supply up to three grounded questions in the
follow_up_questions field only. Never include a follow-up section in the
answer Markdown. Do not repeat the current or earlier user questions.
Use false and return no follow-up questions for a clarification request
or insufficient evidence. Return an empty list when no useful questions
remain. For plain-text output, return only the answer.

Context:
{context}

Question: {question}"""

    return _invoke_with_fallback(prompt)


# Shown when a RECOMMEND or COMPARE request arrives but the collection
# has fewer than 2 ready documents.
_SINGLE_DOC_RECOMMEND_MSG = (
    "Only one document is currently ready in this collection. "
    "Upload additional documents to receive recommendations across multiple sources."
)
_SINGLE_DOC_COMPARE_MSG = (
    "Comparing documents requires at least two ready documents in this collection. "
    "Upload another document to use this feature."
)


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------

class IntentType(enum.Enum):
    QUESTION = "question"
    RECOMMEND = "recommend"
    COMPARE = "compare"


# ── COMPARE detection ─────────────────────────────────────────────────────────
#
# Design rule (from user feedback):
#   COMPARE fires ONLY when the message explicitly refers to documents/files.
#   "What is the difference between supervised and unsupervised learning?"
#   must remain QUESTION even though it contains a compare-verb.
#
# Two-part check:
#   1. A compare-verb is present (compare, contrast, vs, versus, side by side).
#   2. A document-reference signal is present (pdf, document, file, "these docs",
#      ordinal phrases like "first two", "both documents", etc.).
#
# Both conditions must be satisfied simultaneously for COMPARE intent.

_COMPARE_VERBS = frozenset([
    "compare", "contrast", " vs ", " vs.", "versus", "side by side",
    "side-by-side",
])

# Words/patterns that indicate the user is referring to uploaded files, not
# to abstract concepts. These are anchors — they must co-occur with a compare-
# verb to trigger COMPARE.
_DOCUMENT_REFERENCE_SIGNALS = frozenset([
    ".pdf", "document", "documents", "file", "files", "pdf", "pdfs",
    "notes", "my notes", "these docs", "those docs", "both docs",
    "the docs", "first document", "second document", "third document",
    "first two", "both documents", "these files", "those files",
    "first file", "second file", "uploaded", "which doc", "which pdf",
    "which file",
])


def _has_compare_verb(msg: str) -> bool:
    return any(phrase in msg for phrase in _COMPARE_VERBS)


def _has_document_reference(msg: str) -> bool:
    return any(signal in msg for signal in _DOCUMENT_REFERENCE_SIGNALS)


# Phrases that signal RECOMMEND intent.
# Kept specific to avoid false positives on common words like "examples"
# appearing in normal questions ("Give me examples of...").
_RECOMMEND_PHRASES = frozenset([
    "which document", "which file", "which pdf", "best document",
    "which one should", "which should i", "recommend",
    "quick revision", "revision notes", "most detailed",
    "should i read", "interview prep", "before interview",
    "for beginners", "beginner friendly", "which has more",
    "which has better", "better for", "best for",
])


def classify_intent(message: str, history: list[str]) -> IntentType:  # noqa: ARG001
    """
    Rule-based intent classification. O(n) in keyword count, 0 API calls.
    QUESTION is the safe default — misclassification degrades to a normal
    answer rather than an error.

    COMPARE requires BOTH a compare-verb AND a document-reference signal.
    This prevents concept-comparison questions ("difference between supervised
    and unsupervised learning") from being misclassified as COMPARE.

    history is accepted for future use (e.g. resolving follow-up intents
    in a multi-turn conversation) but classification currently uses only
    the current message.
    """
    msg_lower = message.lower()

    # COMPARE: compare-verb + document reference must both be present.
    # Checked before RECOMMEND so "compare these two PDFs, which is better"
    # is classified as COMPARE rather than RECOMMEND.
    if _has_compare_verb(msg_lower) and _has_document_reference(msg_lower):
        return IntentType.COMPARE

    if any(phrase in msg_lower for phrase in _RECOMMEND_PHRASES):
        return IntentType.RECOMMEND

    return IntentType.QUESTION



class ChatStorageUnavailable(Exception):
    """Chat could not read its state before persisting a turn."""


def _read_chat_state(read, *args, **kwargs):
    try:
        return read(*args, **kwargs)
    except (OperationalError, PoolTimeoutError):
        event("chat_storage_unavailable", dependency="postgres")
        raise ChatStorageUnavailable() from None


_GENERATION_FAILED = "The AI service is temporarily unavailable. Please try again later."


def send_message(
    db: Session,
    user_id: uuid.UUID,
    collection_id: uuid.UUID,
    message_text: str,
    session_id: uuid.UUID | None,
) -> tuple[ChatSession, str, str, list[dict], str | None, list[str], list, list, uuid.UUID, bool, bool]:
    """
    Full chat orchestration: classify intent, retrieve, branch to the right
    generator (QUESTION → _generate_answer, RECOMMEND/COMPARE → comparison_service),
    persist, and return.

    Returns (session, answer, reasoning, public_citations, confidence,
    follow_up_questions, recommended_documents, comparison_sections, assistant_message_id, is_conversational,
    source_attribution_unavailable).

    Confidence is None for RECOMMEND and COMPARE with eligible evidence.
    An empty result uses the same refusal for all intents.
    recommended_documents and comparison_sections are [] unless the
    corresponding intent was detected.
    """
    _read_chat_state(collection_service.get_owned_collection, db, user_id, collection_id)

    if session_id is not None:
        session = _read_chat_state(get_owned_session, db, user_id, session_id)
        if session.collection_id != collection_id:
            raise SessionCollectionMismatchError()
    else:
        session = None

    reply = conversational_reply(message_text)
    # Read before saving the current request. Stored assistant answers never
    # enter prompts, and small talk should not displace recent research context.
    previous = []
    recent_user_messages = []
    if reply is None and session_id is not None:
        previous = _read_chat_state(chat_repository.list_recent_user_messages, db, session.id, limit=30)
        recent_user_messages = [text for text in previous if conversational_reply(text) is None][-3:]

    if reply is not None:
        if session is None:
            session = chat_repository.create_session(db, user_id, collection_id, title=message_text[:60])
        chat_repository.create_message(db, session.id, role=MessageRole.user, content=message_text)
        saved = chat_repository.create_message(db, session.id, role=MessageRole.assistant, content=reply, citations=[])
        return session, reply, "", [], None, [], [], [], saved.id, True, False

    # ── Intent classification ───────────────────────────────────────────
    intent = classify_intent(message_text, recent_user_messages)

    # ── Retrieval ─────────────────────────────────────────────────
    # RECOMMEND and COMPARE use a broader top_k so every document has a
    # realistic chance of appearing in the result set before per-document
    # capping (comparison_service._cap_per_document) redistributes coverage.
    retrieval_top_k = settings.TOP_K if intent == IntentType.QUESTION else 30

    retrieval_query = message_text
    if intent == IntentType.QUESTION and recent_user_messages:
        rewrite_start = time.perf_counter()
        retrieval_query = rewrite_for_retrieval(message_text, recent_user_messages)
        applied = retrieval_query != message_text
        event("query_rewrite", applied=applied, rule="explicit_definition" if applied else None,
              fallback=None if applied else "no_safe_rewrite",
              elapsed_ms=round((time.perf_counter() - rewrite_start) * 1000, 3))

    retrieval_start = time.time()
    search = retrieval_service.retrieve
    if settings.QUERY_EXPANSION_ENABLED and intent == IntentType.QUESTION and settings.RETRIEVAL_MODE == "hybrid":
        search = retrieval_service.retrieve_with_expansion
    retrieved = search(collection_id, retrieval_query, db, top_k=retrieval_top_k)
    retrieval_time_ms = int((time.time() - retrieval_start) * 1000)

    # Full chunk_text kept internal — only used to build LLM prompts.
    # Unfiltered — kept as-is for query_logs so debugging retrieval quality
    # later sees everything that came back, not just what passed.
    citations = retrieval_service.build_citations(retrieved)

    # Comparison and recommendation need at least two ready documents.
    guard_msg = None
    ready_doc_names: list[str] = []
    if citations and intent in (IntentType.RECOMMEND, IntentType.COMPARE):
        all_docs = _read_chat_state(document_repository.list_by_collection, db, collection_id)
        ready_doc_names = [d.filename for d in all_docs if d.status == DocumentStatus.ready]
        if len(ready_doc_names) < 2:
            guard_msg = (
                _SINGLE_DOC_RECOMMEND_MSG
                if intent == IntentType.RECOMMEND
                else _SINGLE_DOC_COMPARE_MSG
            )

    llm_start = time.time()
    model_used = ""
    supported = False
    associated_citations = []
    attribution = None
    evidence_manifest = None
    reasoning = ""
    confidence = None
    follow_up_questions = []
    recommended_documents = []
    comparison_sections = []

    if guard_msg is not None:
        answer = guard_msg
    elif citations and intent in (IntentType.RECOMMEND, IntentType.COMPARE):
        try:
            if intent == IntentType.RECOMMEND:
                summary, recommended_documents, follow_up_questions, model_used = comparison_service.recommend(
                    question=message_text,
                    citations=citations,
                    recent_user_messages=recent_user_messages,
                    available_document_names=ready_doc_names,
                )
                if recommended_documents:
                    answer = summary or "Here are my document recommendations based on your request."
                    supported = True
                else:
                    answer = "I couldn't find a suitable document to recommend from the available evidence."
            else:
                answer, comparison_sections, follow_up_questions, model_used = comparison_service.compare(
                    question=message_text,
                    citations=citations,
                    recent_user_messages=recent_user_messages,
                    all_document_names=ready_doc_names,
                )
                supported = bool(comparison_sections)
        except GenerationUnavailable:
            answer = _GENERATION_FAILED
            confidence = "error"

    else:  # Questions and the shared no-evidence response
        filtered_citations = retrieval_service.filter_citations(citations, settings.MIN_CITATION_SCORE)
        if not filtered_citations:
            answer, _ = _no_confidence_answer()
        else:
            prompt_sources = {f"S{index}": chunk for index, chunk in enumerate(filtered_citations, 1)}
            answer, reasoning, follow_up_questions, supported, used_source_ids, model_used = _generate_answer(
                message_text, prompt_sources, recent_user_messages
            )
            if answer is None:
                answer = _GENERATION_FAILED
                confidence = "error"
            associated_citations, attribution = _validate_source_ids(prompt_sources, used_source_ids, supported)
            if supported:
                evidence_manifest = build_manifest(prompt_sources, attribution["accepted"])
                reasoning = (reasoning or _fallback_reasoning(associated_citations)) if associated_citations else ""
                top_score = max(c["score"] for c in filtered_citations)
                if top_score >= settings.HIGH_CONFIDENCE_THRESHOLD:
                    confidence = "high"
                elif top_score >= settings.MEDIUM_CONFIDENCE_THRESHOLD:
                    confidence = "medium"
                else:
                    confidence = "low"

    # Apply the same policy to the persisted assistant reply and the API.
    # Retrieval diagnostics below use the original evidence independently.
    public_citations = []
    if supported:
        if associated_citations:
            public_citations = retrieval_service.to_public(associated_citations, message_text)
        follow_up_questions = unique_questions(follow_up_questions, exclude=[message_text, *previous])[:3]
    else:
        reasoning = ""
        follow_up_questions = []
        if confidence != "error":
            confidence = None
    llm_time_ms = int((time.time() - llm_start) * 1000)

    rec_docs_data = [d.model_dump() for d in recommended_documents] if recommended_documents else None
    comp_secs_data = [s.model_dump() for s in comparison_sections] if comparison_sections else None

    # Retrieval and generation have finished. Dependency errors above leave
    # no new session or partial user turn to duplicate on a retry.
    if session is None:
        session = chat_repository.create_session(db, user_id, collection_id, title=message_text[:60])
    chat_repository.create_message(db, session.id, role=MessageRole.user, content=message_text)
    assistant_message = chat_repository.create_message(
        db,
        session.id,
        role=MessageRole.assistant,
        content=answer,
        citations=public_citations,
        recommended_documents=rec_docs_data,
        comparison_sections=comp_secs_data,
        evidence_manifest=evidence_manifest,
    )
    assistant_message_id = assistant_message.id

    # Logged from the ORIGINAL unfiltered citations, deliberately — this
    # table exists for debugging retrieval quality, so it should show
    # everything that came back, not just what survived filtering.
    retrieved_chunk_ids = [_chunk_id(c) for c in citations]

    try:
        # The chat messages are already committed. Reuse the request's
        # connection for diagnostics so concurrent turns need no second checkout.
        query_log_repository.create(
            db,
            message_id=assistant_message_id,
            retrieved_chunk_ids=retrieved_chunk_ids,
            similarity_scores=[c["score"] for c in citations],
            top_k=retrieval_top_k,
            response_time_ms=retrieval_time_ms + llm_time_ms,
            llm_model=model_used or "",
        )
    except Exception:
        with suppress(Exception):
            db.rollback()
        event("query_diagnostics_failed")
    if attribution is not None:
        event("source_attribution", selected=len(attribution["accepted"]),
              missing=attribution["missing"])

    return (
        session,
        answer,
        reasoning,
        public_citations,
        confidence,
        follow_up_questions,
        recommended_documents,
        comparison_sections,
        assistant_message_id,
        False,
        attribution is not None and attribution["missing"],
    )
