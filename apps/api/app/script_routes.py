import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CreativeBrief
from app.script_model import ScriptRevision
from app.script_schemas import ScriptRevisionCreate, ScriptRevisionRead
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded
from app.services.ai.script_editor import create_script, revise_script


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Story Editor"])


def _latest_revision(db: Session, script_id: uuid.UUID) -> ScriptRevision | None:
    return (
        db.query(ScriptRevision)
        .filter(ScriptRevision.script_id == script_id)
        .order_by(ScriptRevision.revision_number.desc())
        .first()
    )


def _raise_generation_error(exc: Exception, *, script_id: uuid.UUID | None = None):
    if isinstance(exc, AIBudgetExceeded):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    if isinstance(exc, AIProviderError):
        logger.exception("Story Editor provider failed | script_id=%s", script_id)
        raise HTTPException(status_code=502, detail="Script AI generation failed.") from exc
    if isinstance(exc, ValueError):
        logger.exception("Story Editor output validation failed | script_id=%s", script_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail="Unable to save script revision.") from exc


@router.post(
    "/api/v1/creative-briefs/{brief_id}/scripts",
    response_model=ScriptRevisionRead,
    status_code=201,
)
async def create_brief_script(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    brief = db.get(CreativeBrief, brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    try:
        return await create_script(db, brief=brief)
    except (AIBudgetExceeded, AIProviderError, ValueError) as exc:
        _raise_generation_error(exc)
    except Exception as exc:
        db.rollback()
        logger.exception("Script creation failed | brief_id=%s", brief_id)
        raise HTTPException(status_code=500, detail="Unable to create script.") from exc


@router.get(
    "/api/v1/creative-briefs/{brief_id}/scripts",
    response_model=list[ScriptRevisionRead],
)
def list_brief_scripts(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    if db.get(CreativeBrief, brief_id) is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    script_ids = (
        db.query(ScriptRevision.script_id)
        .filter(
            ScriptRevision.creative_brief_id == brief_id,
            ScriptRevision.revision_number == 1,
        )
        .distinct()
        .all()
    )
    latest = [
        revision
        for (script_id,) in script_ids
        if (revision := _latest_revision(db, script_id)) is not None
    ]
    return sorted(latest, key=lambda revision: revision.created_at, reverse=True)


@router.get(
    "/api/v1/scripts/{script_id}",
    response_model=ScriptRevisionRead,
)
def get_script(
    script_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    revision = _latest_revision(db, script_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Script not found.")
    return revision


@router.get(
    "/api/v1/scripts/{script_id}/revisions",
    response_model=list[ScriptRevisionRead],
)
def list_script_revisions(
    script_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    revisions = (
        db.query(ScriptRevision)
        .filter(ScriptRevision.script_id == script_id)
        .order_by(ScriptRevision.revision_number.asc())
        .all()
    )
    if not revisions:
        raise HTTPException(status_code=404, detail="Script not found.")
    return revisions


@router.post(
    "/api/v1/scripts/{script_id}/revisions",
    response_model=ScriptRevisionRead,
    status_code=201,
)
async def revise_existing_script(
    script_id: uuid.UUID,
    payload: ScriptRevisionCreate,
    db: Session = Depends(get_db),
):
    current = _latest_revision(db, script_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Script not found.")
    brief = db.get(CreativeBrief, current.creative_brief_id)
    if brief is None:
        raise HTTPException(status_code=404, detail="Creative brief not found.")

    try:
        return await revise_script(
            db,
            current=current,
            brief=brief,
            instructions=payload.instructions,
        )
    except (AIBudgetExceeded, AIProviderError, ValueError) as exc:
        _raise_generation_error(exc, script_id=script_id)
    except Exception as exc:
        db.rollback()
        logger.exception("Script revision failed | script_id=%s", script_id)
        raise HTTPException(status_code=500, detail="Unable to create script revision.") from exc
