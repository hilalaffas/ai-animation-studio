import io
import logging
import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, Project
from app.services.tts.base import TTSProviderError
from app.services.tts.factory import get_tts_provider, list_tts_providers
from app.speech_generation_model import SpeechGeneration
from app.speech_schemas import (
    SpeechGenerationRead,
    SpeechGenerationRequest,
    SpeechGenerationResponse,
)
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Text to Speech"])


class TTSProviderRead(BaseModel):
    name: str
    configured: bool
    available: bool
    default_voice: str | None
    voices: list[str]


@router.get("/api/v1/tts-providers", response_model=list[TTSProviderRead])
def read_tts_providers():
    return list_tts_providers()


@router.get(
    "/api/v1/projects/{project_id}/speech-generations",
    response_model=list[SpeechGenerationRead],
)
def list_project_speech_generations(
    project_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(SpeechGeneration)
        .filter(SpeechGeneration.project_id == project_id)
        .order_by(SpeechGeneration.created_at.desc())
        .limit(limit)
        .all()
    )


@router.post(
    "/api/v1/projects/{project_id}/speech-generations",
    response_model=SpeechGenerationResponse,
    status_code=201,
)
async def generate_project_speech(
    project_id: uuid.UUID,
    payload: SpeechGenerationRequest,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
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
        result = await get_tts_provider(payload.provider).synthesize(
            payload.text,
            voice=payload.voice,
            length_scale=payload.length_scale,
        )
    except TTSProviderError as exc:
        logger.warning(
            "TTS provider failed | provider=%s | status=%s",
            payload.provider,
            exc.status_code,
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    asset_id = uuid.uuid4()
    object_key = f"projects/{project_id}/assets/{asset_id}.wav"
    uploaded = False
    try:
        upload_asset(
            s3=s3,
            bucket=bucket,
            object_key=object_key,
            file_obj=io.BytesIO(result.audio_bytes),
            content_type=result.content_type,
        )
        uploaded = True
        asset = Asset(
            id=asset_id,
            project_id=project_id,
            file_name=f"{result.provider}_{asset_id.hex[:12]}.wav",
            object_key=object_key,
            content_type=result.content_type,
            size_bytes=len(result.audio_bytes),
        )
        generation = SpeechGeneration(
            id=uuid.uuid4(),
            project_id=project_id,
            asset_id=asset_id,
            text=payload.text,
            provider=result.provider,
            voice=result.voice,
            length_scale=payload.length_scale,
        )
        db.add(asset)
        db.flush()
        db.add(generation)
        db.commit()
        db.refresh(asset)
        db.refresh(generation)
        return SpeechGenerationResponse(asset=asset, generation=generation)
    except Exception as exc:
        db.rollback()
        if uploaded:
            try:
                delete_asset(s3=s3, bucket=bucket, object_key=object_key)
            except Exception:
                logger.exception("Generated audio cleanup failed | asset_id=%s", asset_id)
        logger.exception("Speech generation storage failed | asset_id=%s", asset_id)
        raise HTTPException(
            status_code=503, detail="Audio was generated but could not be saved to project storage."
        ) from exc
