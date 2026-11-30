import io
import logging
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.image_generation_model import ImageGeneration
from app.models import Asset, Project
from app.schemas import AssetRead
from app.services.images.base import IMAGE_EXTENSIONS, ImageProviderError
from app.services.images.factory import get_image_provider, list_image_providers
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Image Generation"])


class ImageGenerationRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2048)
    provider: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_-]{1,32}$",
        description="Image provider; defaults to IMAGE_PROVIDER. See GET /api/v1/image-providers.",
    )
    model: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Model id enabled for the provider; defaults to the provider's default model.",
    )
    steps: int = Field(default=4, ge=1, le=8, description="Ignored by providers without steps.")
    seed: int | None = Field(
        default=None, ge=0, le=2**31 - 1, description="Ignored by providers without seeds."
    )

    @field_validator("prompt")
    @classmethod
    def strip_prompt(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Prompt must not be blank.")
        return value


class ImageProviderRead(BaseModel):
    name: str
    configured: bool
    is_default: bool
    default_model: str | None
    models: list[str]


class ImageGenerationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    asset_id: uuid.UUID
    prompt: str
    provider: str
    model: str
    seed: int | None
    created_at: datetime


class ImageGenerationResponse(BaseModel):
    asset: AssetRead
    generation: ImageGenerationRead


@router.get("/api/v1/image-providers", response_model=list[ImageProviderRead])
def read_image_providers():
    """List image providers, whether they are configured, and their enabled models."""
    return list_image_providers()


@router.get(
    "/api/v1/projects/{project_id}/image-generations",
    response_model=list[ImageGenerationRead],
)
def list_project_image_generations(
    project_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(ImageGeneration)
        .filter(ImageGeneration.project_id == project_id)
        .order_by(ImageGeneration.created_at.desc())
        .limit(limit)
        .all()
    )


@router.post(
    "/api/v1/projects/{project_id}/image-generations",
    response_model=ImageGenerationResponse,
    status_code=201,
)
async def generate_project_image(
    project_id: uuid.UUID,
    payload: ImageGenerationRequest,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")

    # Fail on storage misconfiguration BEFORE spending image-provider quota.
    bucket = os.getenv("S3_BUCKET")
    if not bucket:
        raise HTTPException(status_code=503, detail="Project object storage is not configured.")
    try:
        s3 = get_s3_client()
    except KeyError as exc:
        raise HTTPException(
            status_code=503, detail="Project object storage is not configured."
        ) from exc

    try:
        result = await get_image_provider(payload.provider).generate(
            payload.prompt,
            steps=payload.steps,
            seed=payload.seed,
            model=payload.model,
        )
    except ImageProviderError as exc:
        logger.warning("Image provider request failed | status=%s", exc.status_code)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    asset_id = uuid.uuid4()
    extension = IMAGE_EXTENSIONS.get(result.content_type, ".png")
    file_name = f"{result.provider}_{asset_id.hex[:12]}{extension}"
    object_key = f"projects/{project_id}/assets/{asset_id}{extension}"
    uploaded = False
    try:
        upload_asset(
            s3=s3,
            bucket=bucket,
            object_key=object_key,
            file_obj=io.BytesIO(result.image_bytes),
            content_type=result.content_type,
        )
        uploaded = True
        asset = Asset(
            id=asset_id,
            project_id=project_id,
            file_name=file_name,
            object_key=object_key,
            content_type=result.content_type,
            size_bytes=len(result.image_bytes),
        )
        generation = ImageGeneration(
            id=uuid.uuid4(),
            project_id=project_id,
            asset_id=asset_id,
            prompt=payload.prompt,
            provider=result.provider,
            model=result.model,
            seed=result.seed,
        )
        db.add(asset)
        db.add(generation)
        db.commit()
        db.refresh(asset)
        db.refresh(generation)
        return ImageGenerationResponse(
            asset=asset,
            generation=generation,
        )
    except Exception as exc:
        db.rollback()
        if uploaded:
            try:
                delete_asset(s3=s3, bucket=bucket, object_key=object_key)
            except Exception:
                logger.exception("Image asset cleanup failed | asset_id=%s", asset_id)
        logger.exception("Generated image storage failed | asset_id=%s", asset_id)
        raise HTTPException(
            status_code=503,
            detail="Image was generated but could not be saved to project storage.",
        ) from exc
