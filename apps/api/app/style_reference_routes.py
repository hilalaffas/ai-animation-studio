import logging
import os
import uuid

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded
from app.services.ai.style_reference import analyze_style_reference
from app.services.images.base import detect_image_type
from app.storage import download_asset, get_s3_client

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Style Reference"])


class StyleAnalysisRequest(BaseModel):
    asset_id: uuid.UUID
    notes: str | None = None


class StyleAnalysisResponse(BaseModel):
    asset_id: uuid.UUID
    style_guide: str
    request_id: uuid.UUID
    provider: str
    model: str


@router.post("/api/v1/projects/{project_id}/style-analysis", response_model=StyleAnalysisResponse)
async def analyze_reference_image(
    project_id: uuid.UUID, payload: StyleAnalysisRequest, db: Session = Depends(get_db)
):
    """Read an uploaded reference image (asset) and return a text style guide. Uses AI quota."""
    asset = db.get(Asset, payload.asset_id)
    if asset is None or asset.project_id != project_id:
        raise HTTPException(status_code=404, detail="Image asset not found in this project.")
    try:
        body = download_asset(get_s3_client(), os.environ["S3_BUCKET"], asset.object_key)["Body"].read()
    except (BotoCoreError, ClientError, KeyError) as exc:
        raise HTTPException(status_code=503, detail="Reference image could not be read from storage.") from exc
    mime = detect_image_type(body)
    if mime is None:
        raise HTTPException(status_code=422, detail="Reference must be a JPEG, PNG or WebP image.")
    try:
        guide, execution = await analyze_style_reference(
            db, project_id=project_id, image_bytes=body, mime_type=mime, notes=payload.notes
        )
    except AIBudgetExceeded as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except AIProviderError as exc:
        logger.exception("Style analysis failed | project_id=%s", project_id)
        raise HTTPException(status_code=502, detail="Style analysis failed (vision call).") from exc
    return StyleAnalysisResponse(
        asset_id=asset.id, style_guide=guide, request_id=execution.request_id,
        provider=execution.result.usage.provider, model=execution.result.usage.model,
    )
