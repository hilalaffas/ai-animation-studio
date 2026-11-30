import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScriptDialogue(BaseModel):
    character: str = Field(min_length=1, max_length=120)
    parenthetical: str | None = Field(default=None, max_length=240)
    line: str = Field(min_length=1, max_length=2000)


class ScriptScene(BaseModel):
    scene_number: int = Field(ge=1)
    heading: str = Field(min_length=1, max_length=30)
    location: str = Field(min_length=1, max_length=200)
    time_of_day: str = Field(min_length=1, max_length=80)
    duration_seconds: int = Field(ge=1, le=900)
    action: str = Field(min_length=1, max_length=5000)
    dialogue: list[ScriptDialogue] = Field(default_factory=list, max_length=100)
    transition: str = Field(default="CUT TO:", max_length=80)


class ScriptContent(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    logline: str = Field(min_length=1, max_length=500)
    language: Literal["id", "en"]
    total_duration_seconds: int = Field(ge=15, le=900)
    scenes: list[ScriptScene] = Field(min_length=1, max_length=100)


class ScriptRevisionCreate(BaseModel):
    instructions: str = Field(min_length=5, max_length=3000)


class ScriptRevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    script_id: uuid.UUID
    creative_brief_id: uuid.UUID
    revision_number: int
    parent_revision_id: uuid.UUID | None
    request_id: uuid.UUID
    title: str
    content: ScriptContent
    revision_instructions: str | None
    provider: str
    model: str
    created_at: datetime
