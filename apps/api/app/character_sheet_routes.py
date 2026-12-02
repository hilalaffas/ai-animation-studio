import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.character_sheet_model import CharacterSheet
from app.character_sheet_schemas import CharacterSheetCreate, CharacterSheetRead
from app.database import get_db
from app.models import Asset, Project
from app.services.images.character_sheets import resolve_character, save_character_sheet

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Character Sheets"])


@router.get(
    "/api/v1/projects/{project_id}/character-sheets",
    response_model=list[CharacterSheetRead],
)
def list_project_character_sheets(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(CharacterSheet)
        .filter(CharacterSheet.project_id == project_id)
        .order_by(CharacterSheet.created_at.desc())
        .limit(100)
        .all()
    )


@router.post(
    "/api/v1/projects/{project_id}/character-sheets",
    response_model=CharacterSheetRead,
    status_code=201,
)
def link_existing_asset_as_character_sheet(
    project_id: uuid.UUID,
    payload: CharacterSheetCreate,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    asset = db.get(Asset, payload.asset_id)
    if asset is None or asset.project_id != project_id:
        raise HTTPException(status_code=404, detail="Image asset not found in this project.")
    if not asset.content_type.startswith("image/"):
        raise HTTPException(status_code=422, detail="Character sheets must use an image asset.")
    if db.query(CharacterSheet).filter(CharacterSheet.asset_id == asset.id).first():
        raise HTTPException(status_code=409, detail="This asset is already linked as a character sheet.")

    direction, character = resolve_character(
        db,
        project_id=project_id,
        art_direction_id=payload.art_direction_id,
        character_name=payload.character_name,
    )
    sheet = save_character_sheet(
        db,
        project_id=project_id,
        art_direction_id=direction.id,
        asset_id=asset.id,
        character_name=character["name"],
        source=payload.source.strip(),
        provider=payload.provider.strip() if payload.provider else None,
        model=payload.model.strip() if payload.model else None,
        prompt=payload.prompt.strip() if payload.prompt else None,
    )
    try:
        db.commit()
        db.refresh(sheet)
        return sheet
    except Exception as exc:
        db.rollback()
        logger.exception("Character sheet link failed | asset_id=%s", asset.id)
        raise HTTPException(status_code=503, detail="Character sheet could not be saved.") from exc
