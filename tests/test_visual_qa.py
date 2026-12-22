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
import numpy as np
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.api import chat_routes
from app.core.config import settings
from app.core.chroma_client import get_chroma_client
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.llm import GroqProvider, StructuredResponseError
from app.models import Base, ChatSession, Collection, Document, Message, User
from app.models.document import DocumentStatus
from app.models.chunk import Chunk
from app.schemas.chat import ChatResponse, HistoricalCitation
from app.services import figure_catalog, visual_qa
from app.services.evidence_provenance import EvidenceManifest
from app.utils.visual_pdf import figure_regions, inspect_figures, prepare_figure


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


def test_catalog_can_discover_compact_figure_without_query_number():
    [(page, region, descriptor)] = figure_catalog.scan_figures(compact_raster_pdf())
    assert page == 1 and "Distribution by domain" in descriptor
    assert region.caption == "Figure 4: Distribution by domain."


def wetland_chart_pdf(*, gravel=False):
    """Reproduce the wetland acceptance charts without keeping PDF binaries in Git."""
    with fitz.open() as pdf:
        page = pdf.new_page(width=612, height=792)

        def plot(left, top, width, height, values, unit):
            for value in (0, 4, 8, 12, 16):
                y = top + height * (1 - value / 16)
                page.draw_line((left, y), (left + width, y))
                page.insert_text((left - 28, y + 4), str(value), fontsize=9)
            page.insert_text((left - 15, top - 15), unit, fontsize=9)
            for index, (value, label) in enumerate(zip(values, ("Winter", "Midsummer"))):
                x = left + (index + 0.30) * width / 2
                page.draw_rect((x, top + height * (1 - value / 16), x + width / 5, top + height),
                               color=None, fill=(0.18, 0.45, 0.33))
                page.insert_text((x - 5, top + height + 17), label, fontsize=10)

        if gravel:
            plot(125, 216, 332, 132, (12, 8), "mg/L")
            plot(125, 446, 332, 132, (8, 12), "NTU")
        else:
            plot(118, 237, 338, 280, (12, 4), "mg/L")
        left, top = (125, 216) if gravel else (118, 237)
        page.draw_rect((left + 180, top - 24, left + 190, top - 17), color=None, fill=(0.18, 0.45, 0.33))
        page.insert_text((left + 195, top - 17), "Nitrate samples", fontsize=9)
        return pdf.tobytes()


@pytest.mark.parametrize("gravel", [False, True])
def test_wetland_crop_has_complete_scale_units_grid_and_legend(gravel):
    with fitz.open(stream=wetland_chart_pdf(gravel=gravel), filetype="pdf") as pdf:
        page = pdf[0]
        original = min(figure_regions(page, "", catalog=True), key=lambda region: region.box[1])
        corrected, image = prepare_figure(page, original)
        assert corrected.box != original.box and image
        box = fitz.Rect([value / 1000 for value in corrected.box])
        words = set(page.get_text(clip=box).split())
        assert {"0", "4", "8", "12", "16", "mg/L", "Winter", "Midsummer", "Nitrate", "samples"} <= words
        assert box.y0 < (216 if gravel else 237)
        assert fitz.Pixmap(image).width > 0
        if gravel:
            assert box.y1 < 420 and "NTU" not in words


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
    Base.metadata.create_all(engine, tables=[model.__table__ for model in (User, Collection, Document, Chunk, ChatSession, Message)])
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
        get_chroma_client.cache_clear()
        engine.dispose()


def post(workspace, *, page=2, consent=True, message="How did temperature change in Figure 3?"):
    return workspace.client.post(workspace.route, json={"message": message, "visual": {
        "consent": consent, **({"page": {"document_id": str(workspace.document), "page_number": page}} if page else {}),
    }})


@pytest.fixture
def catalog_workspace(workspace, monkeypatch):
    session_factory = sessionmaker(workspace.engine)
    monkeypatch.setattr(figure_catalog, "SessionLocal", session_factory)
    monkeypatch.setattr(figure_catalog, "get_embedder", lambda: SimpleNamespace(
        encode=lambda texts, **kwargs: np.array([[1.0, 0.0] for _ in texts])))
    monkeypatch.setattr(figure_catalog, "embed_query", lambda question: [1.0, 0.0])
    second_id = uuid4()
    second_path = workspace.path.with_name("other-report.pdf")
    second_path.write_bytes(synthetic_pdf())
    content = "The governing temperature limit for both trials was eight degrees."
    with session_factory.begin() as db:
        collection_id = db.get(Document, workspace.document).collection_id
        db.add(Document(id=second_id, collection_id=collection_id, filename=second_path.name,
                        file_path=str(second_path), status=DocumentStatus.ready))
        db.flush()
        db.add(Chunk(document_id=second_id, page_number=1, chunk_index=0, content=content,
                     chroma_id=f"{second_id}_p1_c0"))
    figure_catalog.backfill()
    assert not figure_catalog.index_document(second_id)  # Completed backfill is resumable.
    workspace.second_id = second_id
    workspace.collection_id = collection_id
    workspace.chunk_text = content
    monkeypatch.setattr(visual_qa.retrieval_service, "retrieve", lambda *args, **kwargs: [])
    monkeypatch.setattr(visual_qa.retrieval_service, "build_citations", lambda _: [
        {"document_id": str(second_id), "document_name": second_path.name, "page_number": 1,
         "chunk_index": 0, "chunk_text": content, "score": 0.8},
    ])
    workspace.mixed_provider = Mock(return_value=SimpleNamespace(
        content='{"answer":"Both plots rise towards the limit.","supported":true,"used_source_ids":["V1","T1","V2"]}'))
    monkeypatch.setattr(visual_qa, "get_llm", lambda _: SimpleNamespace(
        synthesize_visual_once=workspace.mixed_provider, describe_figure_once=workspace.provider))
    return workspace


def test_catalog_cross_document_mixed_answer_and_history(catalog_workspace):
    ws = catalog_workspace
    response = post(ws, page=None, message="Compare the temperature trends against the limit.")
    assert response.status_code == 200, response.text
    result = response.json()
    first, text, second = result["citations"]
    assert {first["document_id"], second["document_id"]} == {str(ws.document), str(ws.second_id)}
    assert all(item["visual_region"] for item in (first, second))
    assert text.get("kind") is None and text["excerpt"] in ws.chunk_text
    assert "figure_source_id" not in response.text and "document_sha256" not in response.text
    ws.provider.assert_not_called()
    ws.mixed_provider.assert_called_once()
    _, images, passages = ws.mixed_provider.call_args.args
    assert len(images) == 2 and len(passages) == 1
    with Session(ws.engine) as db:
        saved = db.get(Message, UUID(result["assistant_message_id"])).evidence_manifest
    assert saved["version"] == 3
    assert saved["passages"][0]["sent_sha256"] == sha256(passages[0][2].encode()).hexdigest()
    assert [item["image_sha256"] for item in saved["figures"]] == [sha256(item[-1]).hexdigest() for item in images]
    history = ws.client.get(f"/sessions/{result['session_id']}/messages").json()
    assert history[-1]["citations"] == result["citations"]


def test_catalog_ambiguous_reused_figure_number_abstains(catalog_workspace):
    ws = catalog_workspace
    response = post(ws, page=None, message="What does Figure 3 show?")
    assert response.status_code == 200 and response.json()["citations"] == []
    ws.mixed_provider.assert_not_called()
    ws.provider.assert_not_called()


def test_catalog_deletion_during_mixed_provider_suppresses_answer_and_cleanup(catalog_workspace):
    ws = catalog_workspace

    def delete_while_waiting(*args):
        with Session(ws.engine) as db:
            db.get(Document, ws.second_id).delete_requested_at = datetime.now(timezone.utc)
            db.commit()
        return ws.mixed_provider.return_value

    ws.mixed_provider.side_effect = delete_while_waiting
    response = post(ws, page=None, message="Compare the temperature trends.")
    assert response.status_code == 200 and not response.json()["citations"]
    assert "unavailable" in response.json()["message"]
    with Session(ws.engine) as db:
        saved = db.get(Message, UUID(response.json()["assistant_message_id"]))
        assert saved.evidence_manifest is None
        hits = figure_catalog.find_figures(db, ws.collection_id, "temperature trend")
        assert hits and all(hit.document_id != ws.second_id for hit in hits)
    figure_catalog.delete_catalog(ws.collection_id, ws.second_id)
    store = figure_catalog._store(ws.collection_id)
    assert not store.get(where={"document_id": str(ws.second_id)}, include=[])["ids"]
    assert store.get(where={"document_id": str(ws.document)}, include=[])["ids"]


def test_catalog_rejects_provider_label_that_was_not_sent(catalog_workspace):
    ws = catalog_workspace
    ws.mixed_provider.return_value = SimpleNamespace(
        content='{"answer":"Incomplete","supported":true,"used_source_ids":["V1","T3"]}')
    response = post(ws, page=None, message="Compare temperature.")
    assert response.status_code == 200
    assert response.json()["confidence"] == "error" and response.json()["citations"] == []


def test_mixed_manifest_restores_two_distinct_regions_on_one_page(workspace):
    doc_id = str(workspace.document)
    digest = sha256(workspace.original).hexdigest()
    figures = tuple(visual_qa._MixedFigureSource(
        source_id=label, document_id=workspace.document, document_sha256=digest,
        document_name="synthetic.pdf", page_number=2, region=box,
        image_sha256="0" * 64, caption_sha256=sha256(b"").hexdigest(),
        visual_id=visual_qa.VisualSource.identity(workspace.document, digest, 2, box),
    ) for label, box in [("V1", (0, 0, 100, 100)), ("V2", (0, 120, 100, 220))])
    manifest = visual_qa.MixedEvidenceManifest(figures=figures, passages=(), selected_source_ids=("V1", "V2"))
    public = [visual_qa.citation_with_region(
        {"document_id": doc_id, "page_number": 2, "kind": "figure", "figure_source_id": label, "excerpt": ""}, manifest
    ) for label in ("V2", "V1", "V3")]
    assert [item["visual_region"]["visual_id"] for item in public[:2]] == [figures[1].visual_id, figures[0].visual_id]
    assert "visual_region" not in public[2]


def test_corrected_wetland_crop_matches_saved_citation_and_history(workspace, monkeypatch):
    data = wetland_chart_pdf(gravel=True)
    workspace.path.write_bytes(data)
    with fitz.open(stream=data, filetype="pdf") as pdf:
        original = min(figure_regions(pdf[0], "", catalog=True), key=lambda region: region.box[1])
        corrected, expected_image = prepare_figure(pdf[0], original)
    monkeypatch.setattr(figure_catalog, "find_figures", lambda *args: [
        figure_catalog.FigureHit(workspace.document, 1, sha256(data).hexdigest(), original)])
    monkeypatch.setattr(visual_qa.retrieval_service, "retrieve", lambda *args, **kwargs: [])
    provider = Mock(return_value=SimpleNamespace(
        content='{"answer":"Nitrate fell from 12 to 8 mg/L.","supported":true,"used_source_ids":["V1"]}'))
    monkeypatch.setattr(visual_qa, "get_llm", lambda _: SimpleNamespace(synthesize_visual_once=provider))
    response = post(workspace, page=None, message="How far did gravel-bed nitrate fall?")
    assert response.status_code == 200, response.text
    result = response.json()
    [citation] = result["citations"]
    assert citation["visual_region"]["box"] == list(corrected.box)
    with Session(workspace.engine) as db:
        row = db.get(Message, UUID(result["assistant_message_id"]))
        [figure] = row.evidence_manifest["figures"]
        assert row.evidence_manifest["version"] == 3
        assert figure["region"] == list(corrected.box) and figure["region"] != list(original.box)
        assert figure["document_sha256"] == sha256(data).hexdigest()
        assert figure["image_sha256"] == sha256(expected_image).hexdigest()
        assert figure["visual_id"] == citation["visual_region"]["visual_id"]
    assert provider.call_args.args[1][0][-1] == expected_image
    history = workspace.client.get(f"/sessions/{result['session_id']}/messages").json()
    assert history[-1]["citations"] == [citation]


def test_mixed_vision_adapter_builds_one_ordered_payload(monkeypatch):
    provider = GroqProvider(settings.VISION_MODEL)
    send = Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(
        finish_reason="stop", message=ChatCompletionMessage(role="assistant", content="{}"))]))
    monkeypatch.setattr(provider, "_request_completion", send)
    provider.synthesize_visual_once("Compare the reports", [
        ("V1", "west.pdf", "West plot", b"west"), ("V2", "east.pdf", "East plot", b"east"),
    ], [("T1", "policy.pdf", "The limit is five.")])
    send.assert_called_once()
    parts = send.call_args.args[0]
    prompt = parts[0]["text"]
    assert all(label in prompt for label in ('"V1"', '"V2"', '"T1"', "The limit is five."))
    assert [b64decode(part["image_url"]["url"].split(",")[1]) for part in parts[1:]] == [b"west", b"east"]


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
