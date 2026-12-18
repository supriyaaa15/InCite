import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_serializer

from app.models.chat import MessageRole


class VisualPageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    page_number: int = Field(ge=1, strict=True)


class VisualQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent: Literal[True]
    page: VisualPageSelection | None = None

    @field_validator("consent", mode="before")
    @classmethod
    def require_explicit_consent(cls, value):
        if value is not True:
            raise ValueError("Explicit visual-processing consent is required")
        return value


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: uuid.UUID | None = None  # omit to start a new session
    visual: VisualQuestion | None = None


class VisualCitationRegion(BaseModel):
    visual_id: str
    box: tuple[int, int, int, int]
    coordinates: Literal["pymupdf-unrotated-cropbox-millipoints-v1"]


class Citation(BaseModel):
    document_name: str
    page_number: int
    excerpt: str
    score: float | None = None
    kind: Literal["figure"] | None = None
    visual_region: VisualCitationRegion | None = None
    document_id: uuid.UUID | None = None

    @model_serializer(mode="wrap")
    def serialize_citation(self, handler):
        data = handler(self)
        if self.kind is None:
            data.pop("kind", None)
        if self.kind != "figure" or self.visual_region is None:
            data.pop("visual_region", None)
        return data


class HistoricalCitation(Citation):
    # Some saved citations predate persisted display excerpts.
    excerpt: str | None = None


class RecommendedDocument(BaseModel):
    document_name: str
    rank: int                # 1 = best match for the user's goal
    suitability_label: str   # dynamic, inferred from the user's request by the LLM
    reason: str              # 1-2 sentences grounded in the document's content


class ComparisonSection(BaseModel):
    title: str    # e.g. "Summary", "Common Concepts", "Key Differences"
    content: str  # prose paragraph grounded in retrieved chunks


class ChatResponse(BaseModel):
    assistant_message_id: uuid.UUID | None = None
    session_id: uuid.UUID
    message: str
    reasoning: str
    citations: list[Citation]
    # Retrieval confidence only applies to supported QA answers.
    # "error" is a generation status for the workspace's failure state.
    confidence: str | None = None
    follow_up_questions: list[str] = []
    # Populated only for RECOMMEND responses
    recommended_documents: list[RecommendedDocument] = []
    # Populated only for COMPARE responses
    comparison_sections: list[ComparisonSection] = []
    is_conversational: bool = False
    source_attribution_unavailable: bool = False


class ChatSessionRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]


class ChatSessionResponse(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    title: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    citations: list[HistoricalCitation] | None
    recommended_documents: list[RecommendedDocument] | None = None
    comparison_sections: list[ComparisonSection] | None = None
    created_at: datetime

    class Config:
        from_attributes = True
