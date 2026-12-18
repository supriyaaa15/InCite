import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class CollectionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class CollectionRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


class CollectionResponse(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime

    class Config:
        from_attributes = True


class CollectionDetailResponse(CollectionResponse):
    visual_qa_enabled: bool = False
