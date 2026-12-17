"""Capture production verification request bodies using a mock-only HTTP transport."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
from unittest.mock import patch

from score_answer_verification import GATES, read_json, validate_gold


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE_CASES = ("SEM01", "SEM05", "SEM14", "SEM18", "SEM19", "SEM20", "SEM21", "SEM22", "SEM24", "SEM27")
BASELINE_FIXTURE_SHA256 = "16ee6e51622e315885ac07f5c4e9f83df2edfd6464f06d4028239ed8534fa76f"
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
SENSITIVE = re.compile(
    r"gsk_[a-z0-9]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:[a-z]:\\\\Users\\\\|/home/)|"
    r"eyJ[\w-]+\.eyJ[\w-]+\.|(?:api[_ -]?key|password|authorization)\s*[:=]",
    re.IGNORECASE,
)


def digest(data):
    return sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"


def run(output, fixture, fixture_hash):
    sys.path.insert(0, str(ROOT))
    import httpx
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core import llm
    from app.models import Base, ChatSession, Chunk, Collection, Document, Message, User
    from app.models.chat import MessageRole
    from app.models.document import DocumentStatus
    from app.services import answer_verification as judge
    from app.services.evidence_provenance import build_manifest

    db = create_engine("sqlite:///" + (output / "synthetic.sqlite").as_posix())
    Base.metadata.create_all(db, tables=[model.__table__ for model in
                             (User, Collection, ChatSession, Document, Chunk, Message)])
    sessions = sessionmaker(bind=db)
    results = []
    schema = None
    try:
        cases = validate_gold(fixture)
        for case_id in CANDIDATE_CASES:
            case = cases[case_id]
            with sessions.begin() as session:
                user = User(email=f"{case_id.lower()}@synthetic.invalid", hashed_password="unused")
                session.add(user)
                session.flush()
                collection = Collection(user_id=user.id, name=case_id)
                session.add(collection)
                session.flush()
                chat = ChatSession(user_id=user.id, collection_id=collection.id)
                doc = Document(collection_id=collection.id, filename="synthetic.pdf",
                               file_path="synthetic.pdf", status=DocumentStatus.ready)
                session.add_all([chat, doc])
                session.flush()
                sources = {}
                for page, (sid, content) in enumerate(case["evidence"].items(), 1):
                    sources[sid] = dict(document_id=str(doc.id), document_name=doc.filename,
                                        page_number=page, chunk_index=0, chunk_text=content)
                    session.add(Chunk(document_id=doc.id, page_number=page, chunk_index=0,
                                      content=content, chroma_id=f"{doc.id}_p{page}_c0"))
                message = Message(session_id=chat.id, role=MessageRole.assistant, content=case["answer"],
                                  evidence_manifest=build_manifest(sources, []), citations=[])
                session.add(message)
                session.flush()
                ids = (user.id, chat.id, message.id)

            bodies, events = [], []

            def intercept(request):
                if request.method != "POST" or str(request.url) != ENDPOINT or bodies:
                    raise ValueError("Unexpected mock request destination or repeat send")
                bodies.append(request.content)
                # Fabricated contract acknowledgement exercises validation and revalidation
                # without producing any factual claim predictions.
                content = json.dumps({"claims": [], "non_factual_segment_ids": [
                    segment.segment_id
                    for segment in judge.segment_answer(case["answer"])
                ]})
                return httpx.Response(200, json={"id": "offline-only", "object": "chat.completion",
                    "created": 0, "model": judge.settings.VERIFICATION_MODEL,
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": content}}]})

            class OfflineClient(httpx.AsyncClient):
                def __init__(self, **options):
                    if options["follow_redirects"] or options["trust_env"] or options["timeout"].connect > 3:
                        raise ValueError("Unexpected HTTP client policy")
                    super().__init__(transport=httpx.MockTransport(intercept), **options)

            with (patch.object(llm.httpx, "AsyncClient", OfflineClient),
                  patch.object(judge, "SessionLocal", sessions),
                  patch.object(judge.settings, "VERIFICATION_ENABLED", True),
                  patch.object(judge, "event", side_effect=lambda _, **fields: events.append(fields))):
                checked = judge.verify_answer(*ids)
            if checked.status != "assessed" or checked.claims or len(bodies) != 1 or events[0].get("revalidation") != "passed":
                raise ValueError(f"{case_id}: offline engine contract check failed")
            body = bodies[0]
            payload = json.loads(body)
            message, = payload["messages"]
            instructions, data = message["content"].split("\nData:\n", 1)
            decoded = json.loads(data)
            expected = {"segments": [{"segment_id": s.segment_id, "text": s.text}
                                     for s in judge.segment_answer(case["answer"])],
                        "passages": [{"source_id": sid, "text": passage} for sid, passage in case["evidence"].items()]}
            if (set(payload) != {"messages", "response_format", "model", "temperature", "n", "stop",
                                 "stream", "max_completion_tokens", "reasoning_effort"}
                    or decoded != expected or SENSITIVE.search(body.decode()) or instructions != judge._INSTRUCTIONS
                    or message["role"] != "user" or payload["model"] != "openai/gpt-oss-120b"
                    or payload["response_format"]["json_schema"]["strict"] is not True
                    or payload["temperature"] != 0.1 or payload["reasoning_effort"] != "low"
                    or payload["stream"] is not False or payload["n"] != 1 or payload["stop"] is not None):
                raise ValueError(f"{case_id}: outbound content screen failed")
            local = {key: payload[key] for key in ("messages", "response_format")}
            estimate = len(json.dumps(local, ensure_ascii=False).encode("utf-8")) + judge.FRAMING_ALLOWANCE
            if estimate > judge.MAX_INPUT or payload["max_completion_tokens"] != judge.MAX_COMPLETION:
                raise ValueError(f"{case_id}: request exceeds budget")
            if schema is not None and payload["response_format"] != schema:
                raise ValueError("Response schema changed between cases")
            schema = payload["response_format"]
            (output / f"{case_id}.body.json").write_bytes(body)
            results.append(dict(case_id=case_id, sha256=digest(body), model=payload["model"],
                                estimated_input_tokens=estimate, max_completion_tokens=judge.MAX_COMPLETION,
                                input_gate="passed", privacy_screen="passed", status="captured_offline"))
    finally:
        db.dispose()
        (output / "synthetic.sqlite").unlink()

    tracked_inputs = ("app/core/config.py", "app/core/llm.py", "app/services/answer_verification.py",
                      "app/services/evidence_provenance.py", "scripts/score_answer_verification.py",
                      "scripts/capture_verification_payloads.py")
    estimates = [row["estimated_input_tokens"] for row in results]
    return {
        "fixture_sha256": fixture_hash,
        "purpose": "bounded_development_regression",
        "case_ids": CANDIDATE_CASES,
        "dependency_versions": {name: version(name) for name in ("groq", "httpx", "pydantic")},
        "code_sha256": {name: digest((ROOT / name).read_bytes()) for name in tracked_inputs},
        "instructions_sha256": digest(instructions.encode()),
        "response_format_sha256": digest(json_bytes(schema)),
        "endpoint": ENDPOINT,
        "method": "POST",
        "generation": {key: value for key, value in payload.items() if key not in local},
        "policy": {"attempts": 1, "sdk_retries": 0, "redirects": False, "fallback": False,
                   "connect_seconds_max": 3, "local_wait_seconds": judge.OPERATION_SECONDS,
                   "input_tokens_max": judge.MAX_INPUT, "framing_tokens_reserved": judge.FRAMING_ALLOWANCE,
                   "claims_max": judge.MAX_CLAIMS, "passages_max": judge.MAX_EVIDENCE},
        "gates": GATES,
        "estimates": dict(minimum=min(estimates), median=median(estimates), maximum=max(estimates)),
        "requests": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Fresh directory outside the repository")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(ROOT):
        parser.error("Payload capture directory must be outside the repository")
    fixture, fixture_hash = read_json(ROOT / "scripts" / "answer_verification_pilot.json")
    if fixture_hash != BASELINE_FIXTURE_SHA256:
        parser.error("Frozen fixture fingerprint mismatch")
    validate_gold(fixture)
    output.mkdir()
    with patch.dict(os.environ, {"GROQ_API_KEY": "offline-capture-placeholder",
                                "GROQ_API_BASE": "https://api.groq.com",
                                "VERIFICATION_MODEL": "openai/gpt-oss-120b",
                                "JWT_SECRET": "offline-capture-placeholder"}):
        manifest = run(output, fixture, fixture_hash)
    (output / "manifest.json").write_bytes(json_bytes(manifest))
    print(f"Captured {len(manifest['requests'])} requests offline.")


if __name__ == "__main__":
    main()
