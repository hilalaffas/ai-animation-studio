
import uuid
from decimal import Decimal

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TaskStatus = Literal[
    "pending",
    "in_progress",
    "completed",
    "failed",
    "cancelled",
]


# ==========================================
# PROJECT SCHEMAS
# ==========================================

class ProjectCreate(BaseModel):
    name: str = Field(
        min_length=2,
        max_length=120,
    )

    description: str | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    status: str
    created_at: datetime


# ==========================================
# TASK SCHEMAS
# ==========================================

class TaskCreate(BaseModel):
    title: str = Field(
        min_length=2,
        max_length=160,
    )

    description: str | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(
        default=None,
        min_length=2,
        max_length=160,
    )

    description: str | None = None

    status: TaskStatus | None = None


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    created_at: datetime
    updated_at: datetime


# ==========================================
# ASSET SCHEMAS
# ==========================================

class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    file_name: str
    object_key: str
    content_type: str
    size_bytes: int
    created_at: datetime

# ==========================================
# AI / PROVIDER SCHEMAS
# ==========================================
class AITestRequest(BaseModel):
    prompt: str = Field(
        min_length=1,
        max_length=10000,
    )

    project_id: uuid.UUID | None = None

class AITestResponse(BaseModel):
    success: bool
    response: str
    request_id: uuid.UUID | None = None

# ==========================================
# AI USAGE LOG SCHEMAS
# ==========================================

class AIUsageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    request_id: uuid.UUID | None = None

    id: uuid.UUID
    project_id: uuid.UUID | None
    provider: str
    model: str
    operation: str
    status: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    duration_ms: int
    estimated_cost_usd: Decimal | None
    error_code: str | None
    created_at: datetime



# ==========================================
# AI USAGE SUMMARY SCHEMAS
# ==========================================

class AIUsageBreakdownRead(BaseModel):
    provider: str
    model: str
    total_attempts: int
    success_attempts: int
    failed_attempts: int
    timeout_attempts: int
    token_reported_attempts: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: Decimal | None
    average_duration_ms: int


class AIUsageSummaryRead(BaseModel):
    period_days: int
    total_attempts: int
    success_attempts: int
    failed_attempts: int
    timeout_attempts: int
    token_reported_attempts: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: Decimal | None
    average_duration_ms: int
    by_model: list[AIUsageBreakdownRead]


# ==========================================
# CREATIVE DIRECTOR SCHEMAS
# ==========================================

class CreativeBriefCreate(BaseModel):
    idea: str = Field(
        min_length=10,
        max_length=5000,
    )

    genre: str = Field(
        default="bebas",
        max_length=100,
    )

    target_audience: str = Field(
        default="umum",
        max_length=120,
    )

    duration_seconds: int = Field(
        default=60,
        ge=15,
        le=900,
    )

    visual_style: str = Field(
        default="bebas",
        max_length=1500,
    )

    tone: str = Field(
        default="bebas",
        max_length=200,
    )

    language: Literal["id", "en"] = "id"


class CharacterBrief(BaseModel):
    name: str
    role: str
    visual_description: str
    personality: str
    motivation: str


class NarrativeBeat(BaseModel):
    name: str
    description: str
    duration_seconds: int = Field(ge=1)


class CreativeBriefContent(BaseModel):
    title: str
    logline: str
    genre: list[str]
    theme: str
    target_audience: str
    duration_seconds: int
    visual_style: str
    color_palette: list[str]
    lighting_direction: str
    atmosphere: str
    premise: str
    synopsis: str
    setting: str
    characters: list[CharacterBrief]
    narrative_beats: list[NarrativeBeat]
    ending: str
    audio_direction: str
    production_notes: list[str]


class CreativeBriefRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    request_id: uuid.UUID
    input_idea: str
    title: str
    content: CreativeBriefContent
    provider: str
    model: str
    created_at: datetime
