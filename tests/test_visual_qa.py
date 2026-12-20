"""Synthetic visual QA with actual PDF crops, temporary SQL and mocked inference."""

from base64 import b64decode
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import fitz
from groq import APIStatusError, RateLimitError
from groq.types.chat import ChatCompletionMessage
import httpx
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api import chat_routes
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.llm import GroqProvider, StructuredResponseError
from app.models import Base, ChatSession, Collection, Document, Message, User
from app.models.document import DocumentStatus
from app.schemas.chat import ChatResponse, HistoricalCitation
from app.services import visual_qa
from app.services.evidence_provenance import EvidenceManifest
from app.utils.visual_pdf import inspect_figures


def tile(color, width=460, height=250):
    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), False)
    image.set_rect(image.irect, color)
    return image.tobytes("png")


def raster_graph(color):
    with fitz.open() as pdf:
        page = pdf.new_page(width=460, height=250)
        page.draw_rect(page.rect, fill=tuple(channel / 255 for channel in color), color=None)
        page.draw_polyline([(40, 25), (40, 215), (430, 215)], color=(1, 1, 1), width=3)
        page.draw_polyline([(40, 201), (160, 66), (410, 40)], color=(1, 1, 1), width=4)
        page.insert_text((410, 235), "2020", color=(1, 1, 1))
        return page.get_pixmap().tobytes("png")


def synthetic_pdf(kind="chart", *, rotated=False, blank_first=False):
    with fitz.open() as pdf:
        if blank_first:
            pdf.new_page()
        page = pdf.new_page(width=620, height=460)
        logo = tile((15, 15, 15), 70, 30)
        page.insert_image(fitz.Rect(50, 20, 120, 50), stream=logo)
        page.insert_image(fitz.Rect(450, 20, 520, 50), stream=logo)
        if kind == "raster":
            page.insert_image(fitz.Rect(50, 130, 260, 250), stream=raster_graph((30, 70, 220)))
            page.insert_image(fitz.Rect(320, 130, 530, 250), stream=raster_graph((220, 30, 20)))
            page.insert_text((50, 269), "Figure 1. Temperature readings.")
            page.insert_text((320, 269), "Figure 2. Rainfall readings.")
        elif kind == "scan":
            page.insert_image(page.rect, stream=tile((150, 150, 150)))
        elif kind == "table":
            for x in (65, 190, 315):
                page.draw_line((x, 110), (x, 240))
            for y in (110, 150, 190, 240):
                page.draw_line((65, y), (315, y))
            for y, row in ((137, ("Year", "Temperature")), (177, ("2010", "8")), (217, ("2020", "3"))):
                for x, value in zip((75, 200), row):
                    page.insert_text((x, y), value)
        elif kind == "diagram":
            page.draw_rect(fitz.Rect(80, 132, 164, 206))
            page.draw_rect(fitz.Rect(264, 132, 348, 206))
            page.draw_polyline([(164, 168), (264, 168), (254, 161)])
            page.insert_text((192, 161), "feeds")
            page.insert_text((103, 177), "Inlet")
            page.insert_text((282, 177), "Filter")
            page.insert_text((80, 225), "Figure 4. Routing diagram.")
        else:
            page.draw_polyline([(90, 100), (90, 236), (410, 236)], width=2)
            page.draw_polyline([(90, 206), (236, 153), (410, 110)], color=(0, 0, 1), width=3)
            page.insert_text((72, 115), "8")
            page.insert_text((390, 250), "2020")
            page.insert_text((88, 269), "Figure 3. Temperature over time.")
        if rotated:
            page.set_cropbox(fitz.Rect(30, 12, 570, 410))
            page.set_rotation(90)
        return pdf.tobytes()


@pytest.mark.parametrize(("kind", "question", "caption"), [
    ("chart", "How did temperature change in Figure 3?", "Temperature"),
    ("diagram", "What does the routing arrow connect?", "Routing"),
    ("raster", "What does the temperature figure show?", "Temperature"),
])
def test_regions_exclude_logos_and_distractor(kind, question, caption):
    region, image = inspect_figures(synthetic_pdf(kind), 1, question, explicit=False)
    assert caption in region.caption and region.box[1] > 50_000
    pixmap = fitz.Pixmap(image)
    assert pixmap.width * pixmap.height <= 1_200_000
    if kind == "raster":
        assert pixmap.pixel(pixmap.width // 2, pixmap.height // 2) == (30, 70, 220)


def test_rotated_cropped_pdf_keeps_physical_page_and_crop():
    data = synthetic_pdf("raster", rotated=True, blank_first=True)
    assert inspect_figures(data, 1, "temperature", explicit=False) is None
    _, image = inspect_figures(data, 2, "temperature", explicit=False)
    pixmap = fitz.Pixmap(image)
    assert pixmap.height > pixmap.width
    assert pixmap.pixel(pixmap.width // 2, pixmap.height // 2) == (30, 70, 220)


def compact_raster_pdf(*, duplicate=False):
    with fitz.open() as graphic:
        chart = graphic.new_page(width=350, height=200)
        chart.draw_circle((85, 100), 75, fill=(1, 0, 0), color=None)
        chart.draw_rect((207, 56, 240, 120), fill=(0, 0, 1), color=None)
        chart.insert_text((250, 95), "Legend")
        image = chart.get_pixmap().tobytes("png")
    with fitz.open() as pdf:
        page = pdf.new_page(width=595, height=842)
        page.insert_text((70, 88), "Ordinary prose in the other column.")
        page.insert_image(fitz.Rect(328, 71, 503, 171), stream=image)
        page.insert_text((306, 193), "Figure 4: Distribution by domain.")
        if duplicate:
            page.insert_image(fitz.Rect(328, 331, 503, 431), stream=image)
            page.insert_text((306, 453), "Figure 4: A second distribution.")
        return pdf.tobytes()


@pytest.mark.parametrize("explicit", [True, False])
def test_numbered_compact_raster_preserves_plot_and_legend(explicit):
    data = compact_raster_pdf()
    region, image = inspect_figures(data, 1, "Which domain leads in Fig. 4?", explicit=explicit)
    assert region.caption == "Figure 4: Distribution by domain."
    assert region.box[0] > 300_000 and region.box[2] < 530_000
    pixmap = fitz.Pixmap(image)
    with fitz.open(stream=data, filetype="pdf") as pdf:
        source = pdf[0].get_image_info()[0]["bbox"]
    for fraction, color in ((0.24, (255, 0, 0)), (0.64, (0, 0, 255))):
        x = source[0] + fraction * (source[2] - source[0])
        y = (source[1] + source[3]) / 2
        px = int((1000 * x - region.box[0]) * pixmap.width / (region.box[2] - region.box[0]))
        py = int((1000 * y - region.box[1]) * pixmap.height / (region.box[3] - region.box[1]))
        assert pixmap.pixel(px, py) == color


@pytest.mark.parametrize("question", [
    "Which domain leads?", "What is shown in Figure 40?", "Compare Figures and Figure 4 to Figure 5.",
])
def test_compact_raster_requires_one_matching_number(question):
    assert inspect_figures(compact_raster_pdf(), 1, question, explicit=True) is None


def test_duplicate_numbered_captions_remain_ambiguous():
    data = compact_raster_pdf(duplicate=True)
    assert inspect_figures(data, 1, "What is shown in Figure 4?", explicit=True) is None
    _, image = inspect_figures(data, 1, "What is shown in Figure 4?", explicit=False)
    assert image is None


def test_scan_table_and_ambiguous_page_are_not_selected():
    assert inspect_figures(synthetic_pdf("scan"), 1, "temperature", explicit=True) is None
    assert inspect_figures(synthetic_pdf("table"), 1, "temperature", explicit=True) is None
    assert inspect_figures(synthetic_pdf("raster"), 1, "What is shown?", explicit=True) is None
    assert inspect_figures(synthetic_pdf("diagram"), 1, "What is shown?", explicit=False) is None
    assert inspect_figures(synthetic_pdf("diagram"), 1, "What is shown?", explicit=True)[1]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "VISUAL_QA_ENABLED", True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    engine = create_engine(f"sqlite:///{tmp_path / 'visual.db'}")
    Base.metadata.create_all(engine, tables=[model.__table__ for model in (User, Collection, Document, ChatSession, Message)])
    owner, collection, document, foreign = [uuid4() for _ in range(4)]
    path = Path(settings.UPLOAD_DIR) / str(owner) / str(collection) / "synthetic.pdf"
    path.parent.mkdir(parents=True)
    original = synthetic_pdf(blank_first=True)
    path.write_bytes(original)
    with Session(engine) as db:
        db.add_all([User(id=owner, email="owner@example.test", hashed_password="synthetic"),
                    User(id=foreign, email="foreign@example.test", hashed_password="synthetic")])
        db.flush()
        db.add(Collection(id=collection, user_id=owner, name="Synthetic"))
        db.flush()
        db.add(Document(id=document, collection_id=collection, filename="synthetic.pdf", file_path=str(path),
                        status=DocumentStatus.ready, page_count=1))
        db.commit()

    def get_test_db():
        with Session(engine) as db:
            yield db

    actor = SimpleNamespace(id=owner)
    app = FastAPI()
    app.include_router(chat_routes.router)
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_db] = get_test_db
    provider = Mock(return_value=SimpleNamespace(content='{"answer":"The plotted line rises.","supported":true,"used_source_ids":["V1"]}'))
    monkeypatch.setattr(visual_qa, "get_llm", lambda _: SimpleNamespace(describe_figure_once=provider))
    try:
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, engine=engine, actor=actor, foreign=foreign, document=document,
                                  original=original, provider=provider, path=path, route=f"/collections/{collection}/chat")
    finally:
        engine.dispose()


def post(workspace, *, page=2, consent=True, message="How did temperature change in Figure 3?"):
    return workspace.client.post(workspace.route, json={"message": message, "visual": {
        "consent": consent, **({"page": {"document_id": str(workspace.document), "page_number": page}} if page else {}),
    }})


def test_named_compact_figure_is_inspected_past_first_three_pages(workspace, monkeypatch):
    workspace.path.write_bytes(compact_raster_pdf())
    retrieve = Mock(return_value=[])
    monkeypatch.setattr(visual_qa.retrieval_service, "retrieve", retrieve)
    monkeypatch.setattr(visual_qa.retrieval_service, "build_citations", lambda _: [
        {"document_id": str(workspace.document), "page_number": page, "chunk_text": text}
        for page, text in [(2, "See Figure 4 for details"), (3, "Figure 40: Different chart"),
                           (4, "Background"), (1, "Prior text Figure 4: Distribution by domain."),
                           (1, "A second passage from the same page")]
    ])
    response = post(workspace, page=None, message="Which domain leads in Figure 4?")
    assert response.status_code == 200, response.text
    [citation] = response.json()["citations"]
    assert citation["document_id"] == str(workspace.document)
    assert citation["page_number"] == 1 and citation["kind"] == "figure"
    retrieve.assert_called_once()
    workspace.provider.assert_called_once()


def test_retrieved_figure_persists_manifest_and_restores_citation(workspace, monkeypatch):
    monkeypatch.setattr(visual_qa.retrieval_service, "retrieve", lambda *args, **kwargs: [])
    monkeypatch.setattr(visual_qa.retrieval_service, "build_citations", lambda _: [
        {"document_id": str(workspace.document), "page_number": 2},
        {"document_id": str(workspace.document), "page_number": 2},
    ])
    response = post(workspace, page=None)
    assert response.status_code == 200, response.text
    result = response.json()
    [citation] = result["citations"]
    assert citation["document_id"] == str(workspace.document)
    assert citation["page_number"] == 2 and citation["kind"] == "figure"
    workspace.provider.assert_called_once()
    question, caption, image = workspace.provider.call_args.args
    assert question == "How did temperature change in Figure 3?"
    assert caption == "Figure 3. Temperature over time."
    with Session(workspace.engine) as db:
        manifest = db.get(Message, UUID(result["assistant_message_id"])).evidence_manifest
        source = visual_qa.VisualEvidenceManifest.model_validate_json(json.dumps(manifest)).sources[0]
        assert source.image_sha256 == sha256(image).hexdigest()
        assert citation["visual_region"] == {
            "visual_id": source.visual_id, "box": list(source.region), "coordinates": source.coordinates,
        }
        assert "visual_region" not in db.get(Message, UUID(result["assistant_message_id"])).citations[0]
        assert "document_sha256" not in response.text and "image_sha256" not in response.text
        assert source.document_sha256 == sha256(workspace.original).hexdigest()
        with pytest.raises(ValidationError):
            visual_qa.VisualSource.model_validate({**source.model_dump(), "visual_id": "forged"})
        with pytest.raises(ValidationError):
            EvidenceManifest.model_validate(manifest)
    history = workspace.client.get(f"/sessions/{result['session_id']}/messages").json()
    assert history[-1]["citations"] == [citation]


@pytest.mark.parametrize("change", ["missing", "wrong_page", "bad_coordinates", "tampered_id"])
def test_invalid_historical_region_leaves_page_citation(workspace, change):
    result = post(workspace).json()
    with Session(workspace.engine) as db:
        message = db.get(Message, UUID(result["assistant_message_id"]))
        raw = json.loads(json.dumps(message.evidence_manifest))
        if change == "missing":
            raw = None
        elif change == "wrong_page":
            message.citations = [{**message.citations[0], "page_number": 1}]
        elif change == "bad_coordinates":
            raw["sources"][0]["coordinates"] = "future"
        else:
            raw["sources"][0]["visual_id"] = "untrusted"
        message.evidence_manifest = raw
        db.commit()

    response = workspace.client.get(f"/sessions/{result['session_id']}/messages")
    assert response.status_code == 200
    [citation] = response.json()[-1]["citations"]
    assert citation["kind"] == "figure" and "visual_region" not in citation
    assert citation["document_id"] == str(workspace.document)


def test_mixed_historical_citations_restore_without_backfill(workspace):
    result = post(workspace).json()
    assistant_id = UUID(result["assistant_message_id"])
    legacy = {"document_id": str(workspace.document), "document_name": "synthetic.pdf",
              "page_number": 1, "score": 0.8}
    ordinary = {**legacy, "excerpt": "Synthetic research evidence."}
    with Session(workspace.engine) as db:
        message = db.get(Message, assistant_id)
        stored = [legacy, ordinary, *message.citations]
        original_manifest = message.evidence_manifest
        message.citations = stored
        db.commit()

    path = f"/sessions/{result['session_id']}/messages"
    response = workspace.client.get(path)
    assert response.status_code == 200
    assert response.json()[-1]["citations"] == [{**legacy, "excerpt": None}, ordinary, *result["citations"]]
    with Session(workspace.engine) as db:
        message = db.get(Message, assistant_id)
        assert message.citations == stored and message.evidence_manifest == original_manifest
    workspace.actor.id = workspace.foreign
    assert workspace.client.get(path).status_code == 404


@pytest.mark.parametrize("excerpt", [None, ["not a string"]])
def test_new_answer_requires_a_text_excerpt(excerpt):
    citation = {"document_name": "synthetic.pdf", "page_number": 2, "score": 0.5}
    fields = {"session_id": uuid4(), "message": "Supported", "reasoning": ""}
    assert ChatResponse(**fields, citations=[{**citation, "excerpt": "Exact source text"}]).citations[0].excerpt
    with pytest.raises(ValidationError):
        ChatResponse(**fields, citations=[citation])
    with pytest.raises(ValidationError):
        ChatResponse(**fields, citations=[{**citation, "excerpt": excerpt}])


@pytest.mark.parametrize("invalid", [{"document_id": "untrusted"}, {"page_number": "unknown"}, {"excerpt": [1]}])
def test_history_rejects_invalid_citation_metadata(invalid):
    with pytest.raises(ValidationError):
        HistoricalCitation.model_validate({"document_name": "synthetic.pdf", "page_number": 2, **invalid})


def test_consent_disabled_and_ownership(workspace, monkeypatch):
    assert post(workspace, consent=False).status_code == 422
    assert post(workspace, consent=1).status_code == 422
    monkeypatch.setattr(settings, "VISUAL_QA_ENABLED", False)
    assert post(workspace).status_code == 403
    monkeypatch.setattr(settings, "VISUAL_QA_ENABLED", True)
    workspace.actor.id = workspace.foreign
    assert post(workspace).status_code == 404
    workspace.provider.assert_not_called()


def test_explicit_page_fallback_and_abstention(workspace, monkeypatch):
    monkeypatch.setattr(visual_qa.retrieval_service, "retrieve", lambda *args, **kwargs: [])
    assert "Choose a PDF" in post(workspace, page=None).json()["message"]
    assert post(workspace, page=2000).json()["citations"] == []
    workspace.provider.assert_not_called()
    workspace.provider.return_value = SimpleNamespace(content='{"answer":"","supported":false,"used_source_ids":[]}')
    result = post(workspace, message="What is shown?").json()
    assert "couldn't determine" in result["message"] and result["citations"] == []
    workspace.provider.assert_called_once()


@pytest.mark.parametrize("failure", [
    TimeoutError(),
    RateLimitError("synthetic", response=httpx.Response(429, request=httpx.Request("POST", "https://example.test")), body={}),
    None,
])
def test_failed_or_invalid_model_response_never_cites(workspace, failure):
    workspace.provider.side_effect = failure
    workspace.provider.return_value = SimpleNamespace(content='{"answer":"fabricated","supported":true,"used_source_ids":["V2"]}')
    result = post(workspace).json()
    assert result["confidence"] == "error" and result["citations"] == []
    workspace.provider.assert_called_once()


@pytest.mark.parametrize("during_provider", [False, True])
def test_deletion_suppresses_evidence(workspace, monkeypatch, during_provider):
    def delete():
        with Session(workspace.engine) as db:
            db.get(Document, workspace.document).delete_requested_at = datetime.now(timezone.utc)
            db.commit()

    if during_provider:
        previous = workspace.provider.return_value

        def run(*args):
            delete()
            return previous

        workspace.provider.side_effect = run
    else:
        discover = visual_qa._discover

        def discover_then_delete(*args):
            result = discover(*args)
            delete()
            return result

        monkeypatch.setattr(visual_qa, "_discover", discover_then_delete)
    result = post(workspace).json()
    assert "unavailable" in result["message"] and result["citations"] == []
    assert workspace.provider.call_count == int(during_provider)
    with Session(workspace.engine) as db:
        assert all(message.evidence_manifest is None for message in db.scalars(select(Message)))


def test_ordinary_chat_never_routes_to_vision(workspace):
    response = workspace.client.post(workspace.route, json={"message": "Hello"})
    assert response.status_code == 200 and response.json()["is_conversational"]
    workspace.provider.assert_not_called()


def test_vision_payload_is_inline_and_one_attempt(monkeypatch):
    provider = GroqProvider("qwen/qwen3.8-27b")
    message = ChatCompletionMessage(role="assistant", content="synthetic result")
    send = Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=message)]))
    monkeypatch.setattr(provider, "_request_completion", send)
    assert provider.describe_figure_once("original question", "source caption", b"synthetic PNG") == message
    send.assert_called_once()
    parts, deadline, connect = send.call_args.args
    assert "original question" in parts[0]["text"] and "source caption" in parts[0]["text"]
    assert "each category name and its individual value with the relevant unit" in parts[0]["text"]
    assert "If giving a combined total, label it separately." in parts[0]["text"]
    assert b64decode(parts[1]["image_url"]["url"].removeprefix("data:image/png;base64,")) == b"synthetic PNG"
    assert 0 < connect <= settings.VISION_TIMEOUT_SECONDS
    assert deadline > 0 and send.call_args.kwargs["max_completion_tokens"] == 768


@pytest.mark.parametrize(("finish_reason", "content", "valid"), [
    ("stop", '{"answer":"The line rises.","supported":true,"used_source_ids":["V1"]}', True),
    ("length", '{"answer":"Incomplete"', False),
    ("stop", None, False),
    (None, None, False),
])
def test_vision_adapter_unwraps_actual_sdk_completion(monkeypatch, finish_reason, content, valid):
    outbound = []

    async def reply(_, request):
        outbound.append(request.method)
        choices = [] if finish_reason is None else [{
            "index": 0, "finish_reason": finish_reason,
            "message": {"role": "assistant", "content": content},
        }]
        return httpx.Response(200, json={
            "id": "synthetic", "object": "chat.completion", "created": 1,
            "model": settings.VISION_MODEL, "choices": choices,
        })

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    provider = GroqProvider(settings.VISION_MODEL)
    if valid:
        assert provider.describe_figure_once("Question", "Caption", b"synthetic PNG").content == content
    else:
        with pytest.raises(StructuredResponseError):
            provider.describe_figure_once("Question", "Caption", b"synthetic PNG")
    assert outbound == ["POST"]


@pytest.mark.parametrize("status", [307, 404, 429])
def test_actual_vision_adapter_never_retries_or_follows_redirects(monkeypatch, status):
    outbound = []

    async def capture(_, request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        outbound.append((json.loads(await request.aread()), request.headers["x-stainless-retry-count"]))
        return httpx.Response(status, headers={"Location": "https://example.test/should-not-send"},
                              json={"error": {"message": "synthetic failure"}})

    monkeypatch.setenv("GROQ_API_BASE", "https://example.test/do-not-send")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", capture)
    with pytest.raises(APIStatusError):
        GroqProvider("qwen/qwen3.8-27b").describe_figure_once("Question", "Caption", b"synthetic PNG")
    [(body, retries)] = outbound
    assert retries == "0" and body["model"] == "qwen/qwen3.8-27b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["content"][1]["type"] == "image_url"
