import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas import AssetRead


class SpeechGenerationRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    provider: str = Field(default="piper", pattern=r"^[A-Za-z0-9_-]{1,32}$")
    voice: str | None = Field(default=None, min_length=1, max_length=160)
    length_scale: float = Field(default=1.0, ge=0.5, le=2.0)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Text must not be blank.")
        return value


class SpeechGenerationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    asset_id: uuid.UUID
    text: str
    provider: str
    voice: str
    length_scale: float
    created_at: datetime


class SpeechGenerationResponse(BaseModel):
    asset: AssetRead
    generation: SpeechGenerationRead
