import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import httpx
from groq import APIStatusError
from sqlalchemy import create_engine, delete
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.retrieved_chunk import RetrievedChunk
from app.models import Base, ChatSession, Collection, Document, Message, User
from app.models.chat import MessageRole
from app.models.document import DocumentStatus
from app.services import chat_service, collection_service, retrieval_service


class TestDocumentEligibility(unittest.TestCase):
    def setUp(self):
        for service in (chat_service, chat_service.comparison_service):
            self.enterContext(patch.object(service, "get_llm", side_effect=AssertionError("Unexpected provider call")))
        # The diagnostics schema uses PostgreSQL arrays, which SQLite does not support.
        self.enterContext(patch.object(chat_service.query_log_repository, "create"))
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine, tables=[
            User.__table__, Collection.__table__, Document.__table__, ChatSession.__table__, Message.__table__,
        ])
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.user_id = uuid4()
        self.other_user_id = uuid4()
        self.collection = uuid4()
        self.other_collection = uuid4()
        self.db.add_all([
            User(id=self.user_id, email="owner@example.test", hashed_password="unused"),
            User(id=self.other_user_id, email="other@example.test", hashed_password="unused"),
            Collection(id=self.collection, user_id=self.user_id, name="Owned"),
            Collection(id=self.other_collection, user_id=self.other_user_id, name="Other"),
        ])
        self.db.commit()
        self.ready = self.make_document("ready", DocumentStatus.ready, legacy=True)
        self.second = self.make_document("another", DocumentStatus.ready)
        self.processing = self.make_document("processing", DocumentStatus.processing)
        self.failed = self.make_document("failed", DocumentStatus.failed)
        self.foreign = self.make_document("foreign", DocumentStatus.ready, self.other_collection)
        self.deleted = self.make_document("deleted", DocumentStatus.ready)
        self.db.execute(delete(Document).where(Document.id == UUID(self.deleted.metadata["document_id"])))
        self.db.commit()
        self.orphan = self.make_chunk(uuid4(), "orphan")

    def make_document(self, name, status, collection=None, legacy=False):
        document_id = uuid4()
        self.db.add(Document(
            id=document_id,
            collection_id=collection or self.collection,
            filename=f"{name}.pdf",
            file_path="synthetic.pdf",
            status=status,
        ))
        self.db.commit()
        chunk = self.make_chunk(document_id, name)
        if legacy:
            del chunk.metadata["document_name"]
        return chunk

    @staticmethod
    def make_chunk(document_id, text):
        return RetrievedChunk(page_content=text, metadata={
            "document_id": str(document_id),
            "document_name": "untrusted.pdf",
            "page_number": 1,
            "chunk_index": 0,
        })

    @staticmethod
    def chunk_id(chunk):
        return f"{chunk.metadata['document_id']}_p1_c0"

    def vector_candidates(self, *chunks):
        def query(*, n_results, **kwargs):
            selected = chunks[:n_results]
            return {
                "documents": [[doc.page_content for doc in selected]],
                "metadatas": [[doc.metadata for doc in selected]],
                "distances": [[i / 10 for i in range(1, len(selected) + 1)]],
            }

        self.store = Mock()
        self.store.query.side_effect = query
        self.enterContext(patch.object(retrieval_service, "get_existing_collection_store", return_value=self.store))
        self.enterContext(patch.object(retrieval_service, "embed_query", return_value=[1.0, 0.0]))
        return self.store

    def bm25_candidates(self, *chunks, hydrated=None):
        ranked = [(self.chunk_id(doc), 10.0 - i) for i, doc in enumerate(chunks)]
        self.enterContext(patch.object(retrieval_service, "_bm25_retrieve", return_value=ranked))
        documents = hydrated if hydrated is not None else {self.chunk_id(doc): doc for doc in chunks}

        def fetch(ids, include):
            found = [chunk_id for chunk_id in ids if chunk_id in documents]
            return {
                "ids": found,
                "documents": [documents[chunk_id].page_content for chunk_id in found],
                "metadatas": [documents[chunk_id].metadata for chunk_id in found],
            }

        self.store.get.side_effect = fetch
        return self.store

    def retrieve(self, mode="vector", top_k=5):
        with patch.object(settings, "RETRIEVAL_MODE", mode):
            return retrieval_service.retrieve(self.collection, "query", self.db, top_k=top_k)

    def test_vector_filters_ineligible_and_refills_in_rank_order(self):
        store = self.vector_candidates(
            self.processing, self.failed, self.deleted, self.orphan, self.foreign, self.second, self.ready,
        )
        with patch.object(self.db, "execute", wraps=self.db.execute) as execute:
            results = self.retrieve(top_k=2)
        self.assertEqual([(d.page_content, score) for d, score in results], [("another", .6), ("ready", .7)])
        self.assertEqual([d.metadata["document_name"] for d, _ in results], ["another.pdf", "ready.pdf"])
        self.assertEqual([c["score"] for c in retrieval_service.build_citations(results)], [.4, .3])
        self.assertEqual(execute.call_count, 1)
        store.query.assert_called_once_with(
            query_embeddings=[[1.0, 0.0]], n_results=8, include=["documents", "metadatas", "distances"],
        )

    def test_hybrid_keeps_original_fusion_scores_and_admits_valid_bm25_only_hit(self):
        self.vector_candidates(self.deleted, self.ready)
        store = self.bm25_candidates(self.deleted, self.foreign, self.second, self.ready)
        results = self.retrieve("hybrid", top_k=2)
        self.assertEqual([d.page_content for d, _ in results], ["ready", "another"])
        self.assertAlmostEqual(results[0][1], 1 / (settings.BM25_RRF_K + 2) + 1 / (settings.BM25_RRF_K + 4))
        self.assertAlmostEqual(results[1][1], 1 / (settings.BM25_RRF_K + 3))
        self.assertEqual(
            [c["score"] for c in retrieval_service.build_citations(results)],
            [round(score * (settings.BM25_RRF_K + 1) / 2, 4) for _, score in results],
        )
        self.assertEqual(store.get.call_args.kwargs["ids"], [self.chunk_id(self.second)])

    def test_hybrid_rejects_mismatched_hydrated_metadata(self):
        self.vector_candidates(self.ready)
        mismatched = self.make_chunk(UUID(self.ready.metadata["document_id"]), "wrong chunk")
        self.bm25_candidates(self.second, hydrated={self.chunk_id(self.second): mismatched})
        self.assertEqual([d.page_content for d, _ in self.retrieve("hybrid")], ["ready"])

    def test_reranker_only_receives_eligible_text(self):
        self.vector_candidates(self.processing, self.ready, self.failed, self.second)
        self.bm25_candidates(self.processing, self.ready, self.second)
        reranker = Mock()
        reranker.predict.return_value = [1.0, 3.0]
        with patch.object(retrieval_service, "_get_reranker", return_value=reranker):
            results = self.retrieve("hybrid_rerank", top_k=2)
        reranker.predict.assert_called_once_with([("query", "ready"), ("query", "another")])
        self.assertEqual([(d.page_content, score) for d, score in results], [("another", 3.0), ("ready", 1.0)])
        self.assertEqual([c["score"] for c in retrieval_service.build_citations(results)], [.9526, .7311])

    def test_vector_fallback_still_checks_eligibility(self):
        self.vector_candidates(self.failed, self.ready)
        with patch.object(retrieval_service, "_bm25_retrieve", side_effect=RuntimeError):
            self.assertEqual([d.page_content for d, _ in self.retrieve("hybrid")], ["ready"])

    def test_malformed_metadata_is_ignored(self):
        self.vector_candidates(RetrievedChunk(page_content="malformed"), self.ready)
        self.assertEqual([d.page_content for d, _ in self.retrieve()], ["ready"])

    def test_no_candidates_skips_eligibility_query(self):
        self.vector_candidates()
        with patch.object(self.db, "execute") as execute:
            self.assertEqual(self.retrieve(), [])
        execute.assert_not_called()

    def test_pending_document_and_collection_are_ineligible(self):
        self.vector_candidates(self.ready, self.second)
        timestamp = datetime.now(timezone.utc)
        self.db.get(Document, UUID(self.ready.metadata["document_id"])).delete_requested_at = timestamp
        self.db.commit()
        self.assertEqual([doc.page_content for doc, _ in self.retrieve()], ["another"])
        self.db.get(Collection, self.collection).delete_requested_at = timestamp
        self.db.commit()
        self.assertEqual(self.retrieve(), [])

    def test_missing_database_session_skips_search(self):
        store = self.vector_candidates(self.ready)
        self.assertEqual(retrieval_service.retrieve(self.collection, "query", None), [])
        store.query.assert_not_called()

    def save_history(self, *turns):
        session_id = uuid4()
        self.db.add(ChatSession(id=session_id, user_id=self.user_id, collection_id=self.collection))
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for index, (role, content) in enumerate(turns):
            self.db.add(Message(
                session_id=session_id,
                role=role,
                content=content,
                created_at=start + timedelta(seconds=index),
            ))
        self.db.commit()
        return session_id

    def chat(self, question, user_id=None, mode="vector", session_id=None):
        session = SimpleNamespace(id=uuid4())
        with patch.object(settings, "RETRIEVAL_MODE", mode), \
             patch.object(chat_service.chat_repository, "create_session", return_value=session), \
             patch.object(chat_service.chat_repository, "create_message", return_value=SimpleNamespace(id=uuid4())), \
             patch.object(chat_service.query_log_repository, "create"):
            return chat_service.send_message(self.db, user_id or self.user_id, self.collection, question, session_id)

    def test_other_user_is_rejected_before_vector_search(self):
        store = self.vector_candidates(self.ready)
        with self.assertRaises(collection_service.CollectionNotFoundError):
            self.chat("What is covered?", self.other_user_id)
        store.query.assert_not_called()

    def test_all_invalid_skips_generation_for_every_intent(self):
        self.vector_candidates(self.processing, self.failed, self.deleted, self.foreign, self.orphan)
        self.bm25_candidates(self.orphan, self.deleted, self.foreign)
        session_id = self.save_history((MessageRole.assistant, "Historical excerpt: deleted"))
        questions = ("What is covered?", "Compare ready.pdf and another.pdf", "Which PDF should I read?")
        with patch.object(chat_service, "_invoke_with_fallback") as answer_provider, \
             patch.object(chat_service.comparison_service, "_llm_structured_call") as comparison_provider, \
             patch.object(retrieval_service, "_get_reranker") as reranker:
            for mode in ("vector", "hybrid", "hybrid_rerank"):
                for question in questions:
                    with self.subTest(mode=mode, question=question):
                        result = self.chat(question, mode=mode, session_id=session_id)
                        self.assertEqual(result[1], chat_service._no_confidence_answer()[0])
                        self.assertEqual(result[3], [])
            answer_provider.assert_not_called()
            comparison_provider.assert_not_called()
            reranker.assert_not_called()

    def test_failed_sql_check_refuses_and_rolls_back(self):
        self.vector_candidates(self.ready)
        failure = OperationalError("synthetic read", {}, RuntimeError())
        execute = self.db.execute

        def fail_eligibility_query(statement, *args, **kwargs):
            if [column["name"] for column in statement.column_descriptions] == ["id", "filename"]:
                raise failure
            return execute(statement, *args, **kwargs)

        with patch.object(self.db, "execute", side_effect=fail_eligibility_query), \
             patch.object(self.db, "rollback", wraps=self.db.rollback) as rollback, \
             patch.object(chat_service, "_invoke_with_fallback") as provider:
            with self.assertRaises(retrieval_service.RetrievalUnavailable):
                self.chat("What is covered?")
        rollback.assert_called_once()
        provider.assert_not_called()

    def test_qa_prompt_and_citations_only_include_eligible_chunks(self):
        self.ready.page_content = "Fixture overview. The marker is blue."
        self.ready.metadata["page_number"] = 3
        self.second.page_content = "The marker is stored in the cabinet."
        self.second.metadata["page_number"] = 7
        self.vector_candidates(self.deleted, self.foreign, self.ready, self.second)
        with patch.object(chat_service, "_invoke_with_fallback", return_value=("Answer", "Sources", [], True, ["S1", "S2"], "test")) as provider:
            result = self.chat("What color is the marker?")
        prompt = provider.call_args.args[0]
        self.assertIn("[Page 3, ready.pdf]\nFixture overview. The marker is blue.", prompt)
        self.assertIn("[Page 7, another.pdf]\nThe marker is stored in the cabinet.", prompt)
        for excluded in ("deleted", "foreign", "untrusted.pdf"):
            self.assertNotIn(excluded, prompt)
        self.assertEqual(result[3], [
            {"document_id": self.ready.metadata["document_id"], "document_name": "ready.pdf", "page_number": 3,
             "excerpt": "The marker is blue.", "score": 0.7},
            {"document_id": self.second.metadata["document_id"], "document_name": "another.pdf", "page_number": 7,
             "excerpt": "The marker is stored in the cabinet.", "score": 0.6},
        ])

    def test_qa_refuses_when_all_eligible_chunks_are_below_threshold(self):
        self.vector_candidates(self.ready)
        with patch.object(settings, "MIN_CITATION_SCORE", 0.95), \
             patch.object(chat_service, "_invoke_with_fallback") as provider:
            result = self.chat("What is covered?")
        provider.assert_not_called()
        self.assertEqual(result[1], chat_service._no_confidence_answer()[0])
        self.assertEqual(result[3], [])
        self.assertIsNone(result[4])

    def test_qa_provider_failure_reports_error_without_citation_cards(self):
        self.vector_candidates(self.ready)
        for status, code, attempts in (
            (401, "invalid_api_key", 1),
            (429, "rate_limit_exceeded", 2),
        ):
            with self.subTest(status=status):
                request = httpx.Request("POST", "https://example.invalid")
                error = APIStatusError(
                    "Synthetic provider failure",
                    response=httpx.Response(status, request=request),
                    body={"code": code},
                )
                provider = Mock()
                provider.generate_structured.side_effect = error
                provider.generate_text.side_effect = error
                with patch.object(chat_service, "get_llm", return_value=provider), \
                     patch.object(settings, "RETRIEVAL_MODE", "vector"), \
                     patch.object(settings, "LLM_FALLBACK_MODELS", "synthetic-fallback"), \
                     patch.object(chat_service.query_log_repository, "create"):
                    session, answer, reasoning, citations, confidence, followups, *_ = (
                        chat_service.send_message(self.db, self.user_id, self.collection, "What is covered?", None)
                    )
                self.assertEqual(provider.generate_structured.call_count, attempts)
                provider.generate_text.assert_not_called()
                self.assertEqual(answer, "The AI service is temporarily unavailable. Please try again later.")
                self.assertEqual(reasoning, "")
                self.assertEqual(confidence, "error")
                self.assertEqual(followups, [])
                self.assertEqual(citations, [])
                history = chat_service.list_messages(self.db, self.user_id, session.id)
                self.assertEqual(history[-1].content, answer)
                self.assertEqual(history[-1].citations, [])

    def test_qa_citation_provenance_does_not_validate_an_unsupported_claim(self):
        self.ready.page_content = "The marker is blue."
        self.vector_candidates(self.ready)
        unsupported = "The marker is red. [Page 99, unrelated.pdf]"
        provider = Mock()
        provider.generate_structured.return_value = chat_service.AnswerWithReasoning(
            answer=unsupported, reasoning="Fixture", has_supported_answer=True, used_source_ids=["S1"],
        )
        with patch.object(chat_service, "get_llm", return_value=provider):
            result = self.chat("What color is the marker?")
        prompt, _ = provider.generate_structured.call_args.args
        self.assertIn("[Page 1, ready.pdf]\nThe marker is blue.", prompt)
        self.assertEqual(result[1], unsupported)
        self.assertEqual(result[3], [
            {"document_id": self.ready.metadata["document_id"], "document_name": "ready.pdf", "page_number": 1,
             "excerpt": "The marker is blue.", "score": 0.9},
        ])

    def test_comparison_and_recommendation_prompts_only_include_eligible_chunks(self):
        self.vector_candidates(self.processing, self.ready, self.deleted, self.second, self.foreign)
        response = SimpleNamespace(summary="Summary", rankings=[], sections=[], follow_up_questions=[])
        with patch.object(chat_service.comparison_service, "_llm_structured_call", return_value=(response, "synthetic")) as provider:
            self.chat("Compare ready.pdf and another.pdf")
            self.chat("Which PDF should I read?")
        self.assertEqual(provider.call_count, 2)
        for call in provider.call_args_list:
            prompt = call.args[0]
            self.assertIn("[Page 1]: ready", prompt)
            self.assertIn("[Page 1]: another", prompt)
            for invalid_text in ("processing", "deleted", "foreign", "untrusted.pdf"):
                self.assertNotIn(invalid_text, prompt)

    def test_unavailable_assistant_history_is_excluded_from_all_three_prompts(self):
        unavailable = (self.deleted, self.processing, self.failed)
        old_answers = [f"Historical excerpt: {chunk.page_content}" for chunk in unavailable]
        prior_question = "I am studying for a networking exam."
        session_id = self.save_history(
            (MessageRole.user, prior_question),
            *((MessageRole.assistant, answer) for answer in old_answers),
        )
        self.vector_candidates(*unavailable, self.ready, self.second)
        response = SimpleNamespace(summary="Summary", rankings=[], sections=[], follow_up_questions=[])
        with patch.object(chat_service, "_invoke_with_fallback", return_value=("Answer", "Sources", [], True, ["S1", "S2"], "test")) as qa, \
             patch.object(chat_service.comparison_service, "_llm_structured_call", return_value=(response, "synthetic")) as other:
            self.chat("What is covered?", session_id=session_id)
            self.chat("Compare ready.pdf and another.pdf", session_id=session_id)
            self.chat("Which PDF should I read?", session_id=session_id)
        qa.assert_called_once()
        self.assertEqual(other.call_count, 2)
        self.assertNotIn(prior_question, qa.call_args.args[0])
        for call in other.call_args_list:
            self.assertIn(prior_question, call.args[0])
        for call in qa.call_args_list + other.call_args_list:
            prompt = call.args[0]
            self.assertIn("ready.pdf", prompt)
            for chunk, old_answer in zip(unavailable, old_answers):
                self.assertNotIn(old_answer, prompt)
                self.assertNotIn(f"\n{chunk.page_content}\n", prompt)
                self.assertNotIn(f"]: {chunk.page_content}\n", prompt)

    def test_standalone_question_after_visual_turn_uses_current_question_and_evidence(self):
        figure_question = "In Figure 4, what percentage belongs to Religion & Culture?"
        session_id = self.save_history((MessageRole.user, figure_question),
                                       (MessageRole.assistant, "Figure 4 reports 13%."))
        current = "Which department issued the rubrics sheet?"
        self.ready.page_content = "The Department of Engineering issued the rubrics sheet."
        self.vector_candidates(self.ready)

        def respond(prompt):
            answer = "Figure 4 reports 13%." if figure_question in prompt else "Department of Engineering."
            return answer, "", [], True, ["S1"], "test"

        with patch.object(chat_service, "_invoke_with_fallback", side_effect=respond) as provider, \
             patch.object(retrieval_service, "retrieve", wraps=retrieval_service.retrieve) as search:
            result = self.chat(current, session_id=session_id)
        self.assertEqual(search.call_args.args[1], current)
        self.assertEqual(result[1], "Department of Engineering.")
        prompt = provider.call_args.args[0]
        self.assertIn(f"Question: {current}", prompt)
        self.assertIn(self.ready.page_content, prompt)
        self.assertNotIn("Figure 4", prompt)
        self.assertEqual(result[3][0]["document_id"], self.ready.metadata["document_id"])

    def test_qa_followup_uses_recent_user_messages_and_keeps_display_history(self):
        user_questions = ["Old topic", "What is a router?", "How does routing work?", "What is static routing?"]
        prior_answer = "A historical assistant explanation about static routing."
        session_id = self.save_history(
            *((MessageRole.user, question) for question in user_questions),
            (MessageRole.assistant, prior_answer),
            (MessageRole.user, "THANKS A LOT!"),
            (MessageRole.user, "hello whatsup"),
            (MessageRole.user, "What can InCite do?"),
        )
        self.save_history((MessageRole.user, "Unrelated session question"))
        self.vector_candidates(self.ready)
        with patch.object(chat_service, "_invoke_with_fallback", return_value=("Follow-up answer", "Sources", [], True, ["S1", "S2"], "test")) as provider:
            result = self.chat("When should I use it?", session_id=session_id)
        self.assertEqual(result[1], "Follow-up answer")
        prompt = provider.call_args.args[0]
        positions = [prompt.index(question) for question in user_questions[1:]]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(prompt.count("When should I use it?"), 1)
        social = ["THANKS A LOT!", "hello whatsup", "What can InCite do?"]
        for excluded in (user_questions[0], prior_answer, "Unrelated session question", *social):
            self.assertNotIn(excluded, prompt)
        display_history = chat_service.list_messages(self.db, self.user_id, session_id)
        self.assertEqual([message.content for message in display_history], [*user_questions, prior_answer, *social])

    def test_contextual_rewrite_changes_only_one_retrieval_and_preserves_eligibility(self):
        original = "How does it work?"
        rewritten = "How does a ratchet work?"
        session_id = self.save_history(
            (MessageRole.user, "What is a ratchet?"),
            (MessageRole.assistant, "What is a spring?"),
            (MessageRole.user, "Thanks!"),
        )
        self.vector_candidates(self.deleted, self.processing, self.foreign, self.ready)
        provider = Mock()
        provider.generate_structured.return_value = chat_service.AnswerWithReasoning(
            answer="An answer", reasoning="", has_supported_answer=True,
            follow_up_questions=[original], used_source_ids=["S1"],
        )
        with (
            patch.object(settings, "RETRIEVAL_MODE", "vector"),
            patch.object(retrieval_service, "retrieve", wraps=retrieval_service.retrieve) as search,
            patch.object(chat_service, "get_llm", return_value=provider),
            patch.object(retrieval_service, "to_public", wraps=retrieval_service.to_public) as excerpts,
        ):
            result = chat_service.send_message(self.db, self.user_id, self.collection, original, session_id)

        search.assert_called_once_with(self.collection, rewritten, self.db, top_k=settings.TOP_K)
        provider.generate_structured.assert_called_once()
        provider.generate_text.assert_not_called()
        prompt = provider.generate_structured.call_args.args[0]
        self.assertIn(f"Question: {original}", prompt)
        self.assertNotIn(rewritten, prompt)
        self.assertNotIn("What is a spring?", prompt)
        self.assertEqual([c["document_id"] for c in result[3]], [self.ready.metadata["document_id"]])
        self.assertEqual(result[5], [])
        self.assertEqual(excerpts.call_args.args[1], original)
        saved = chat_service.list_messages(self.db, self.user_id, session_id)
        user_messages = [message.content for message in saved if message.role == MessageRole.user]
        self.assertEqual(user_messages.count(original), 1)
        self.assertNotIn(rewritten, user_messages)

    def test_expansion_checks_real_eligibility_and_keeps_generation_on_original(self):
        from app.core import bm25_store
        from app.core.terminology import build_terminology

        eligible = self.ready
        ineligible = (self.foreign, self.deleted, self.processing, self.failed)
        terms = build_terminology(
            ["Variable Control Assembly (VCA)."] + ["Voltage Check Array (VCA)."] * len(ineligible),
            [self.chunk_id(chunk) for chunk in (eligible, *ineligible)],
            [chunk.metadata for chunk in (eligible, *ineligible)],
        )
        self.vector_candidates(*ineligible, eligible)
        self.bm25_candidates(eligible)
        provider = Mock()
        provider.generate_structured.return_value = chat_service.AnswerWithReasoning(
            answer="Synthetic answer", reasoning="", has_supported_answer=True, used_source_ids=["S1"],
        )
        original = "How does it work without a timer?"
        session_id = self.save_history((MessageRole.user, "What is VCA?"))
        snapshot = SimpleNamespace(terminology=terms)
        with (
            patch.object(settings, "RETRIEVAL_MODE", "hybrid"),
            patch.object(settings, "QUERY_EXPANSION_ENABLED", True),
            patch.object(bm25_store, "get_cached_index", return_value=snapshot),
            patch.object(retrieval_service, "retrieve", wraps=retrieval_service.retrieve) as retrieve,
            patch.object(chat_service, "get_llm", return_value=provider),
        ):
            result = chat_service.send_message(self.db, self.user_id, self.collection, original, session_id)

        self.assertEqual([call.args[1] for call in retrieve.call_args_list], [
            "How does VCA work without a timer?",
            "How does variable control assembly work without a timer?",
        ])
        provider.generate_structured.assert_called_once()
        provider.generate_text.assert_not_called()
        self.assertIn(f"Question: {original}", provider.generate_structured.call_args.args[0])
        self.assertEqual([item["document_id"] for item in result[3]], [eligible.metadata["document_id"]])
        messages = chat_service.list_messages(self.db, self.user_id, session_id)
        self.assertCountEqual([m.content for m in messages if m.role == MessageRole.user], ["What is VCA?", original])

    def test_rewriter_is_bypassed_for_foreign_sessions_and_other_intents(self):
        session = ChatSession(user_id=self.other_user_id, collection_id=self.collection, title="Other")
        self.db.add(session)
        self.db.commit()
        history = self.save_history((MessageRole.user, "What is a ratchet?"))
        self.vector_candidates()
        with patch.object(chat_service, "rewrite_for_retrieval", side_effect=AssertionError("rewriter called")):
            with self.assertRaises(chat_service.ChatSessionNotFoundError):
                self.chat("How does it work?", session_id=session.id)
            self.chat("Hello!", session_id=history)
            self.chat("Compare the documents", session_id=history)
            self.chat("Which document should I read?", session_id=history)

    def test_followup_reads_at_most_thirty_prior_user_messages(self):
        outside_window = "Out of window research request"
        session_id = self.save_history(
            (MessageRole.user, outside_window),
            *[(MessageRole.user, "Hi!") for _ in range(30)],
        )
        self.vector_candidates(self.ready)
        with patch.object(chat_service, "_invoke_with_fallback", return_value=("Answer", "Sources", [], True, ["S1", "S2"], "test")) as provider:
            self.chat("Explain it further", session_id=session_id)
        prompt = provider.call_args.args[0]
        self.assertNotIn(outside_window, prompt)
        self.assertNotIn("Earlier user messages:", prompt)
        self.assertIn("Explain it further", prompt)

    def test_greeting_with_document_question_still_uses_fresh_evidence(self):
        message = "Hi, explain Bitcoin mining"
        self.vector_candidates(self.ready)
        with patch.object(chat_service, "_invoke_with_fallback", return_value=("Answer", "Sources", [], True, ["S1", "S2"], "test")) as provider:
            result = self.chat(message)
        self.assertFalse(result[-2])
        self.assertTrue(result[3])
        self.assertIn(message, provider.call_args.args[0])

    def test_followups_exclude_current_and_prior_questions_before_limiting_to_three(self):
        old = "What does the document cover?"
        current = "How does the procedure work?"
        session_id = self.save_history(
            (MessageRole.user, old),
            *((MessageRole.user, f"Additional context {i}") for i in range(4)),
        )
        self.vector_candidates(self.ready)
        provider = Mock()
        provider.generate_structured.return_value = chat_service.AnswerWithReasoning(
            answer="Here are the documented steps.", reasoning="", has_supported_answer=True,
            follow_up_questions=[old.upper(), current[:-1] + " ?", "What comes first?",
                                 " WHAT COMES FIRST? ", "What is measured?", "What comes next?", "What is last?"],
        )
        with patch.object(chat_service, "get_llm", return_value=provider):
            result = self.chat(current, session_id=session_id)
        self.assertEqual(result[5], ["What comes first?", "What is measured?", "What comes next?"])
        prompt = provider.generate_structured.call_args.args[0]
        self.assertIn("follow_up_questions field only", prompt)
        self.assertNotIn(old, prompt)
        provider.generate_text.assert_not_called()

    def test_comparison_followup_can_use_document_names_from_prior_user_message(self):
        session_id = self.save_history(
            (MessageRole.user, "I want to study ready.pdf and another.pdf."),
            (MessageRole.assistant, "Historical reply without document names."),
        )
        self.vector_candidates(self.ready, self.second)
        response = SimpleNamespace(sections=[], follow_up_questions=[])
        with patch.object(chat_service.comparison_service, "_llm_structured_call", return_value=(response, "synthetic")) as provider:
            self.chat("Compare both PDFs", session_id=session_id)
        provider.assert_called_once()
        prompt = provider.call_args.args[0]
        self.assertIn("Document: ready.pdf", prompt)
        self.assertIn("Document: another.pdf", prompt)
        self.assertNotIn("Historical reply without document names", prompt)

    def test_comparison_followup_clarifies_when_only_assistant_named_documents(self):
        session_id = self.save_history(
            (MessageRole.user, "I need some revision material."),
            (MessageRole.assistant, "I recommend ready.pdf and another.pdf."),
        )
        self.vector_candidates(self.ready, self.second)
        response = SimpleNamespace(sections=[], follow_up_questions=[])
        with patch.object(chat_service.comparison_service, "_llm_structured_call", return_value=(response, "synthetic")) as provider:
            result = self.chat("Compare both PDFs", session_id=session_id)
        self.assertIn("Which documents would you like me to compare?", result[1])
        provider.assert_not_called()
