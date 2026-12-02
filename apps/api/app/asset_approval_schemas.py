import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas import AssetRead

ApprovalStatus = Literal["pending", "approved", "changes_requested", "rejected"]
ApprovalDecision = Literal["approved", "changes_requested", "rejected"]


class AssetApprovalCreate(BaseModel):
    decision: ApprovalDecision
    comment: str | None = Field(default=None, max_length=2000)
    reviewer_label: str | None = Field(default=None, max_length=120)


class AssetApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    asset_id: uuid.UUID
    status: ApprovalDecision
    comment: str | None
    reviewer_label: str | None
    created_at: datetime


class AssetApprovalQueueItem(BaseModel):
    asset: AssetRead
    status: ApprovalStatus
    comment: str | None = None
    reviewer_label: str | None = None
    review_count: int
    reviewed_at: datetime | None = None
