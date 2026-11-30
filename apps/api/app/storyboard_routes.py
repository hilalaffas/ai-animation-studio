import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CreativeBrief
from app.storyboard_model import Storyboard
from app.storyboard_schemas import StoryboardRead
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded
from app.services.ai.storyboard import create_storyboard


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Storyboard"])


@router.post(
    "/api/v1/creative-briefs/{brief_id}/storyboards",
    response_model=StoryboardRead,
    status_code=201,
)
async def create_brief_storyboard(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    brief = db.get(CreativeBrief, brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    try:
        return await create_storyboard(db, brief=brief)
    except AIBudgetExceeded as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except AIProviderError as exc:
        logger.exception("Storyboard provider failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=502, detail="Storyboard AI generation failed.") from exc
    except ValueError as exc:
        logger.exception("Storyboard validation failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Storyboard creation failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=500, detail="Unable to create storyboard.") from exc


@router.get(
    "/api/v1/creative-briefs/{brief_id}/storyboards",
    response_model=list[StoryboardRead],
)
def list_brief_storyboards(
    brief_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    brief = db.get(CreativeBrief, brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    return (
        db.query(Storyboard)
        .filter(Storyboard.creative_brief_id == brief_id)
        .order_by(Storyboard.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get(
    "/api/v1/storyboards/{storyboard_id}",
    response_model=StoryboardRead,
)
def get_storyboard(
    storyboard_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    storyboard = db.get(Storyboard, storyboard_id)
    if storyboard is None:
        raise HTTPException(status_code=404, detail="Storyboard not found.")
    return storyboard
