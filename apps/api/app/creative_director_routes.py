import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CreativeBrief, Project
from app.schemas import CreativeBriefCreate, CreativeBriefRead
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded
from app.services.ai.creative_director import create_creative_brief


logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/api/v1/projects/{project_id}/creative-briefs",
    response_model=CreativeBriefRead,
    status_code=201,
)
async def create_project_creative_brief(
    project_id: uuid.UUID,
    payload: CreativeBriefCreate,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found.",
        )

    try:
        return await create_creative_brief(
            db,
            project_id=project_id,
            payload=payload,
        )
    except AIBudgetExceeded as exc:
        headers = (
            {"Retry-After": str(exc.retry_after)}
            if exc.retry_after is not None
            else None
        )
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers=headers,
        ) from exc
    except AIProviderError as exc:
        logger.exception("Creative Director provider failed")
        raise HTTPException(
            status_code=502,
            detail="Creative Director AI generation failed.",
        ) from exc
    except ValueError as exc:
        logger.exception("Creative Director output validation failed")
        raise HTTPException(
            status_code=502,
            detail="AI returned an invalid creative brief. Please retry.",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Creative Brief creation failed")
        raise HTTPException(
            status_code=500,
            detail="Unable to save creative brief.",
        ) from exc


@router.get(
    "/api/v1/projects/{project_id}/creative-briefs",
    response_model=list[CreativeBriefRead],
)
def list_project_creative_briefs(
    project_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found.",
        )

    return (
        db.query(CreativeBrief)
        .filter(CreativeBrief.project_id == project_id)
        .order_by(CreativeBrief.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get(
    "/api/v1/creative-briefs/{brief_id}",
    response_model=CreativeBriefRead,
)
def get_creative_brief(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    brief = db.get(CreativeBrief, brief_id)

    if brief is None:
        raise HTTPException(
            status_code=404,
            detail="Creative brief not found.",
        )

    return brief
