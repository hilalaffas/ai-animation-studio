import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EpisodeCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    animation_job_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


class EpisodeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    status: Literal[
        "queued", "assembling", "pending_approval", "approved",
        "changes_requested", "rejected", "failed",
    ]
    manifest: dict[str, Any]
    output_asset_id: uuid.UUID | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class EpisodeApprovalCreate(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    comment: str | None = Field(default=None, max_length=2000)
    reviewer_label: str | None = Field(default=None, max_length=120)


class EpisodeApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    episode_id: uuid.UUID
    decision: str
    comment: str | None
    reviewer_label: str | None
    created_at: datetime


class EpisodeQCReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    episode_id: uuid.UUID
    asset_id: uuid.UUID
    status: Literal["passed", "failed"]
    checks: list[dict[str, Any]]
    created_at: datetime
