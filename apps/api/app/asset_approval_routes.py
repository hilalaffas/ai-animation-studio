import logging
import uuid
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.asset_approval_model import AssetApproval
from app.asset_approval_schemas import (
    AssetApprovalCreate,
    AssetApprovalQueueItem,
    AssetApprovalRead,
)
from app.database import get_db
from app.models import Asset, Project

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Asset Approvals"])
MediaFilter = Literal["all", "image", "audio", "video"]
APPROVABLE_MEDIA_TYPES = ("image/", "audio/", "video/")


def _matches_media_type(content_type: str, media_type: MediaFilter) -> bool:
    if media_type == "all":
        return content_type.startswith(APPROVABLE_MEDIA_TYPES)
    return content_type.startswith(f"{media_type}/")


@router.get(
    "/api/v1/projects/{project_id}/asset-approvals",
    response_model=list[AssetApprovalQueueItem],
)
def list_project_asset_approvals(
    project_id: uuid.UUID,
    media_type: MediaFilter = Query(default="all"),
    status: Literal["pending", "approved", "changes_requested", "rejected"] | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")

    assets = (
        db.query(Asset)
        .filter(Asset.project_id == project_id)
        .order_by(Asset.created_at.desc())
        .limit(500)
        .all()
    )
    assets = [asset for asset in assets if _matches_media_type(asset.content_type, media_type)]
    asset_ids = [asset.id for asset in assets]
    approvals_by_asset: dict[uuid.UUID, list[AssetApproval]] = defaultdict(list)
    if asset_ids:
        approvals = (
            db.query(AssetApproval)
            .filter(AssetApproval.project_id == project_id, AssetApproval.asset_id.in_(asset_ids))
            .order_by(AssetApproval.created_at.desc(), AssetApproval.id.desc())
            .all()
        )
        for approval in approvals:
            approvals_by_asset[approval.asset_id].append(approval)

    queue = []
    for asset in assets:
        history = approvals_by_asset[asset.id]
        latest = history[0] if history else None
        current_status = latest.status if latest else "pending"
        if status and current_status != status:
            continue
        queue.append(
            AssetApprovalQueueItem(
                asset=asset,
                status=current_status,
                comment=latest.comment if latest else None,
                reviewer_label=latest.reviewer_label if latest else None,
                review_count=len(history),
                reviewed_at=latest.created_at if latest else None,
            )
        )
        if len(queue) >= limit:
            break
    return queue


@router.get(
    "/api/v1/projects/{project_id}/assets/{asset_id}/approvals",
    response_model=list[AssetApprovalRead],
)
def list_asset_approval_history(
    project_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    asset = db.get(Asset, asset_id)
    if asset is None or asset.project_id != project_id:
        raise HTTPException(status_code=404, detail="Asset not found in this project.")
    return (
        db.query(AssetApproval)
        .filter(AssetApproval.project_id == project_id, AssetApproval.asset_id == asset_id)
        .order_by(AssetApproval.created_at.desc(), AssetApproval.id.desc())
        .limit(100)
        .all()
    )


@router.post(
    "/api/v1/projects/{project_id}/assets/{asset_id}/approvals",
    response_model=AssetApprovalRead,
    status_code=201,
)
def review_project_asset(
    project_id: uuid.UUID,
    asset_id: uuid.UUID,
    payload: AssetApprovalCreate,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    asset = db.get(Asset, asset_id)
    if asset is None or asset.project_id != project_id:
        raise HTTPException(status_code=404, detail="Asset not found in this project.")
    if not asset.content_type.startswith(APPROVABLE_MEDIA_TYPES):
        raise HTTPException(
            status_code=422,
            detail="Only image, audio, and video assets can be reviewed.",
        )

    approval = AssetApproval(
        project_id=project_id,
        asset_id=asset_id,
        status=payload.decision,
        comment=payload.comment.strip() if payload.comment and payload.comment.strip() else None,
        reviewer_label=(
            payload.reviewer_label.strip()
            if payload.reviewer_label and payload.reviewer_label.strip()
            else None
        ),
    )
    try:
        db.add(approval)
        db.commit()
        db.refresh(approval)
        return approval
    except Exception as exc:
        db.rollback()
        logger.exception("Asset approval could not be recorded | asset_id=%s", asset_id)
        raise HTTPException(status_code=503, detail="Approval decision could not be saved.") from exc
