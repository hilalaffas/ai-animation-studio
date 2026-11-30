import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.art_direction_model import ArtDirection
from app.art_direction_schemas import ArtDirectionRead
from app.database import get_db
from app.models import CreativeBrief
from app.services.ai.art_director import create_art_direction
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Art Director"])


@router.post(
    "/api/v1/creative-briefs/{brief_id}/art-directions",
    response_model=ArtDirectionRead,
    status_code=201,
)
async def create_brief_art_direction(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    brief = db.get(CreativeBrief, brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    try:
        return await create_art_direction(db, brief=brief)
    except AIBudgetExceeded as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except AIProviderError as exc:
        logger.exception("Art Director provider failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=502, detail="Art direction generation failed.") from exc
    except ValueError as exc:
        logger.exception("Art Director output validation failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Art direction creation failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=500, detail="Unable to create art direction.") from exc


@router.get(
    "/api/v1/creative-briefs/{brief_id}/art-directions",
    response_model=list[ArtDirectionRead],
)
def list_brief_art_directions(
    brief_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(CreativeBrief, brief_id) is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")
    return (
        db.query(ArtDirection)
        .filter(ArtDirection.creative_brief_id == brief_id)
        .order_by(ArtDirection.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get(
    "/api/v1/art-directions/{art_direction_id}",
    response_model=ArtDirectionRead,
)
def get_art_direction(
    art_direction_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    art_direction = db.get(ArtDirection, art_direction_id)
    if art_direction is None:
        raise HTTPException(status_code=404, detail="Art direction not found.")
    return art_direction
