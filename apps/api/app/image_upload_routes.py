import io
import logging
import os
import uuid
from datetime import datetime
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db
from app.character_sheet_schemas import CharacterSheetSelection
from app.image_upload_model import ImageUpload
from app.models import Asset, Project
from app.schemas import AssetRead
from app.services.images.base import (
    IMAGE_EXTENSIONS,
    MAX_IMAGE_BYTES,
    detect_image_type,
)
from app.services.images.character_sheets import resolve_character, save_character_sheet
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Image Uploads"])


class ImageUploadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    asset_id: uuid.UUID
    source: str
    provider: str | None
    model: str | None
    prompt: str | None
    notes: str | None
    created_at: datetime


class ImageUploadResponse(BaseModel):
    asset: AssetRead
    upload: ImageUploadRead


@router.post(
    "/api/v1/projects/{project_id}/image-uploads",
    response_model=ImageUploadResponse,
    status_code=201,
)
def upload_project_image(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    source: str = Form(default="manual_web", min_length=1, max_length=40),
    provider: str | None = Form(default=None, max_length=80),
    model: str | None = Form(default=None, max_length=160),
    prompt: str | None = Form(default=None, max_length=2048),
    notes: str | None = Form(default=None, max_length=2000),
    art_direction_id: uuid.UUID | None = Form(default=None),
    character_name: str | None = Form(default=None, max_length=120),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")
    if not source.strip():
        raise HTTPException(status_code=400, detail="Source must not be blank.")
    if bool(art_direction_id) != bool(character_name and character_name.strip()):
        raise HTTPException(
            status_code=422,
            detail="art_direction_id and character_name must be provided together.",
        )
    sheet_context = None
    if art_direction_id and character_name:
        sheet_context = resolve_character(
            db,
            project_id=project_id,
            art_direction_id=art_direction_id,
            character_name=character_name,
        )

    image_bytes = file.file.read(MAX_IMAGE_BYTES + 1)
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 20 MiB upload limit.")
    content_type = detect_image_type(image_bytes)
    if content_type is None:
        raise HTTPException(
            status_code=415,
            detail="Unsupported image format. Upload a JPEG, PNG, or WebP image.",
        )

    bucket = os.getenv("S3_BUCKET")
    if not bucket:
        raise HTTPException(status_code=503, detail="Project object storage is not configured.")
    try:
        s3 = get_s3_client()
    except KeyError as exc:
        raise HTTPException(
            status_code=503, detail="Project object storage is not configured."
        ) from exc

    normalized_name = file.filename.replace("\\", "/")
    file_name = PurePosixPath(normalized_name).name
    if not file_name or len(file_name) > 255:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    asset_id = uuid.uuid4()
    object_key = (
        f"projects/{project_id}/assets/{asset_id}"
        f"{IMAGE_EXTENSIONS[content_type]}"
    )
    uploaded = False
    try:
        upload_asset(
            s3=s3,
            bucket=bucket,
            object_key=object_key,
            file_obj=io.BytesIO(image_bytes),
            content_type=content_type,
        )
        uploaded = True
        asset = Asset(
            id=asset_id,
            project_id=project_id,
            file_name=file_name,
            object_key=object_key,
            content_type=content_type,
            size_bytes=len(image_bytes),
        )
        metadata = ImageUpload(
            id=uuid.uuid4(),
            project_id=project_id,
            asset_id=asset_id,
            source=source.strip(),
            provider=provider.strip() if provider and provider.strip() else None,
            model=model.strip() if model and model.strip() else None,
            prompt=prompt.strip() if prompt and prompt.strip() else None,
            notes=notes.strip() if notes and notes.strip() else None,
        )
        db.add(asset)
        db.flush()
        db.add(metadata)
        if sheet_context:
            direction, character = sheet_context
            save_character_sheet(
                db,
                project_id=project_id,
                art_direction_id=direction.id,
                asset_id=asset_id,
                character_name=character["name"],
                source="manual_upload",
                provider=provider.strip() if provider and provider.strip() else None,
                model=model.strip() if model and model.strip() else None,
                prompt=prompt.strip() if prompt and prompt.strip() else None,
            )
        db.commit()
        db.refresh(asset)
        db.refresh(metadata)
        return ImageUploadResponse(asset=asset, upload=metadata)
    except Exception as exc:
        db.rollback()
        if uploaded:
            try:
                delete_asset(s3=s3, bucket=bucket, object_key=object_key)
            except Exception:
                logger.exception("Manual image cleanup failed | asset_id=%s", asset_id)
        logger.exception("Manual image upload failed | project_id=%s", project_id)
        raise HTTPException(
            status_code=503, detail="Image upload could not be saved to project storage."
        ) from exc


@router.get(
    "/api/v1/projects/{project_id}/image-uploads",
    response_model=list[ImageUploadRead],
)
def list_project_image_uploads(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(ImageUpload)
        .filter(ImageUpload.project_id == project_id)
        .order_by(ImageUpload.created_at.desc())
        .limit(100)
        .all()
    )
