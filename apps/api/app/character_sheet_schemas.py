import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CharacterSheetSelection(BaseModel):
    art_direction_id: uuid.UUID
    character_name: str = Field(min_length=1, max_length=120)


class CharacterSheetCreate(CharacterSheetSelection):
    asset_id: uuid.UUID
    source: str = Field(default="linked_asset", min_length=1, max_length=40)
    provider: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=160)
    prompt: str | None = Field(default=None, max_length=4096)


class CharacterSheetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    art_direction_id: uuid.UUID
    asset_id: uuid.UUID
    character_name: str
    source: str
    provider: str | None
    model: str | None
    prompt: str | None
    created_at: datetime
