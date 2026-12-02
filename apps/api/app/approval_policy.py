"""Human-review policy for generated assets.

``APPROVAL_MODE=manual`` (default): every image/audio/video must be approved by a person
(dashboard ``/approvals``) before it can be animated or assembled.

``APPROVAL_MODE=auto``: the pipeline may continue without a person. Assets that have no
decision yet are approved automatically with reviewer label ``auto`` (append-only, so a
person can still add ``changes_requested`` / ``rejected`` later). An asset that a person
already rejected or sent back for changes is NEVER overridden.
"""

import os
import uuid

from sqlalchemy.orm import Session

from app.asset_approval_model import AssetApproval


def approval_mode() -> str:
    mode = os.getenv("APPROVAL_MODE", "manual").strip().lower()
    return mode if mode in {"manual", "auto"} else "manual"


def auto_approve_pending(db: Session, project_id: uuid.UUID, asset_ids: set[uuid.UUID]) -> None:
    """In auto mode, approve assets that have no review decision yet. No-op in manual mode."""
    if approval_mode() != "auto" or not asset_ids:
        return
    reviewed = {
        row[0]
        for row in db.query(AssetApproval.asset_id)
        .filter(AssetApproval.project_id == project_id, AssetApproval.asset_id.in_(asset_ids))
        .distinct()
        .all()
    }
    for asset_id in asset_ids - reviewed:
        db.add(
            AssetApproval(
                project_id=project_id,
                asset_id=asset_id,
                status="approved",
                comment="Auto-approved (APPROVAL_MODE=auto).",
                reviewer_label="auto",
            )
        )
    db.commit()
