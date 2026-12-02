import asyncio
import io
import logging
import os
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.animation_model import AnimationJob, AnimationJobCheckpoint
from app.animation_schemas import (
    AnimationCheckpointRead,
    AnimationJobCreate,
    AnimationJobRead,
)
from app.approval_policy import auto_approve_pending
from app.asset_approval_model import AssetApproval
from app.database import get_db
from app.models import Asset, Project
from app.services.animation.worker import (
    AnimationWorkerError,
    render_animation,
    worker_available,
)
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Animation Engine"])


def _latest_approvals(db: Session, project_id: uuid.UUID, asset_ids: set[uuid.UUID]):
    if not asset_ids:
        return {}
    decisions = (
        db.query(AssetApproval)
        .filter(
            AssetApproval.project_id == project_id,
            AssetApproval.asset_id.in_(asset_ids),
        )
        .order_by(AssetApproval.created_at.desc(), AssetApproval.id.desc())
        .all()
    )
    latest = {}
    for decision in decisions:
        latest.setdefault(decision.asset_id, decision)
    return latest


def _checkpoint(db: Session, job_id: uuid.UUID, event_type: str, **details):
    db.add(
        AnimationJobCheckpoint(
            animation_job_id=job_id,
            event_type=event_type,
            details=details,
        )
    )


def _validate_approved_inputs(db: Session, project_id: uuid.UUID, payload: AnimationJobCreate):
    layer_asset_ids = {layer.asset_id for layer in payload.layers}
    required_ids = set(layer_asset_ids)
    if payload.audio_asset_id:
        required_ids.add(payload.audio_asset_id)
    assets = {
        asset.id: asset
        for asset in db.query(Asset)
        .filter(Asset.project_id == project_id, Asset.id.in_(required_ids))
        .all()
    }
    missing_ids = required_ids - assets.keys()
    if missing_ids:
        raise HTTPException(status_code=404, detail="One or more input assets are not in this project.")

    for asset_id in layer_asset_ids:
        if not assets[asset_id].content_type.startswith("image/"):
            raise HTTPException(status_code=422, detail="Animation layers must reference image assets.")
    if payload.audio_asset_id:
        audio = assets[payload.audio_asset_id]
        if audio.content_type not in {"audio/wav", "audio/x-wav"}:
            raise HTTPException(status_code=422, detail="The animation worker currently accepts WAV audio only.")

    auto_approve_pending(db, project_id, required_ids)
    latest = _latest_approvals(db, project_id, required_ids)
    unapproved = [str(asset_id) for asset_id in required_ids if latest.get(asset_id, None) is None or latest[asset_id].status != "approved"]
    if unapproved:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Every image and audio input must have a current approved decision before animation.",
                "asset_ids": unapproved,
            },
        )


@router.get("/api/v1/animation-worker")
def read_animation_worker_status():
    return {"configured": bool(os.getenv("ANIMATION_WORKER_URL")), "available": worker_available()}


@router.post(
    "/api/v1/projects/{project_id}/animation-jobs",
    response_model=AnimationJobRead,
    status_code=201,
)
def create_animation_job(
    project_id: uuid.UUID,
    payload: AnimationJobCreate,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    _validate_approved_inputs(db, project_id, payload)
    job = AnimationJob(
        project_id=project_id,
        title=payload.title.strip(),
        manifest=payload.model_dump(mode="json"),
    )
    db.add(job)
    try:
        db.commit()
        db.refresh(job)
        _checkpoint(db, job.id, "queued")
        db.commit()
        return job
    except Exception as exc:
        db.rollback()
        logger.exception("Animation job creation failed | project_id=%s", project_id)
        raise HTTPException(status_code=503, detail="Animation job could not be saved.") from exc


@router.get(
    "/api/v1/projects/{project_id}/animation-jobs",
    response_model=list[AnimationJobRead],
)
def list_project_animation_jobs(
    project_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(AnimationJob)
        .filter(AnimationJob.project_id == project_id)
        .order_by(AnimationJob.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/api/v1/animation-jobs/{job_id}", response_model=AnimationJobRead)
def get_animation_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.get(AnimationJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    return job


@router.post(
    "/api/v1/animation-jobs/{job_id}/retry",
    response_model=AnimationJobRead,
)
def retry_animation_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.query(AnimationJob).filter(AnimationJob.id == job_id).with_for_update().first()
    if job is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    if job.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed animation jobs can be retried.")
    try:
        max_attempts = int(os.getenv("ANIMATION_MAX_ATTEMPTS", "2"))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="ANIMATION_MAX_ATTEMPTS must be an integer.") from exc
    if max_attempts < 1 or max_attempts > 5:
        raise HTTPException(status_code=503, detail="ANIMATION_MAX_ATTEMPTS must be between 1 and 5.")
    if job.attempt_count >= max_attempts:
        raise HTTPException(status_code=409, detail="The animation job reached its retry limit.")
    prior_error = job.error_message
    job.status = "queued"
    job.error_message = None
    _checkpoint(db, job.id, "retry_queued", prior_error=prior_error, attempt=job.attempt_count + 1)
    db.commit()
    db.refresh(job)
    return job


@router.get(
    "/api/v1/animation-jobs/{job_id}/checkpoints",
    response_model=list[AnimationCheckpointRead],
)
def list_animation_checkpoints(job_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(AnimationJob, job_id) is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    return (
        db.query(AnimationJobCheckpoint)
        .filter(AnimationJobCheckpoint.animation_job_id == job_id)
        .order_by(AnimationJobCheckpoint.created_at.asc())
        .all()
    )


@router.post(
    "/api/v1/animation-jobs/{job_id}/render",
    response_model=AnimationJobRead,
)
async def render_animation_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = (
        db.query(AnimationJob)
        .filter(AnimationJob.id == job_id)
        .with_for_update()
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    if job.status != "queued":
        raise HTTPException(status_code=409, detail=f"Animation job is already {job.status}.")
    if not os.getenv("S3_BUCKET"):
        raise HTTPException(status_code=503, detail="Project object storage is not configured.")
    if not worker_available():
        raise HTTPException(status_code=503, detail="Animation render worker is not running.")

    manifest = AnimationJobCreate.model_validate(job.manifest)
    _validate_approved_inputs(db, job.project_id, manifest)
    job.status = "running"
    job.attempt_count += 1
    job.error_message = None
    _checkpoint(db, job.id, "render_started", attempt=job.attempt_count)
    db.commit()

    started_at = time.monotonic()
    try:
        video_bytes = await asyncio.to_thread(
            render_animation,
            str(job.id),
            str(job.project_id),
            job.manifest,
        )
    except AnimationWorkerError as exc:
        job.status = "failed"
        job.error_message = str(exc)
        _checkpoint(db, job.id, "render_failed", error=job.error_message)
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        job.status = "failed"
        job.error_message = "Unexpected animation render failure."
        _checkpoint(db, job.id, "render_failed", error=job.error_message)
        db.commit()
        logger.exception("Animation render failed | job_id=%s", job_id)
        raise HTTPException(status_code=502, detail=job.error_message) from exc

    asset_id = uuid.uuid4()
    object_key = f"projects/{job.project_id}/assets/{asset_id}.mp4"
    try:
        s3 = get_s3_client()
    except Exception as exc:
        job.status = "failed"
        job.error_message = "Project storage is unavailable after render."
        _checkpoint(db, job.id, "storage_failed", error=job.error_message)
        db.commit()
        logger.exception("Animation storage client creation failed | job_id=%s", job_id)
        raise HTTPException(status_code=503, detail=job.error_message) from exc
    uploaded = False
    try:
        upload_asset(
            s3=s3,
            bucket=os.environ["S3_BUCKET"],
            object_key=object_key,
            file_obj=io.BytesIO(video_bytes),
            content_type="video/mp4",
        )
        uploaded = True
        asset = Asset(
            id=asset_id,
            project_id=job.project_id,
            file_name=f"scene_{job.id.hex[:12]}.mp4",
            object_key=object_key,
            content_type="video/mp4",
            size_bytes=len(video_bytes),
        )
        db.add(asset)
        db.flush()
        job.output_asset_id = asset_id
        job.status = "completed"
        job.render_duration_ms = int((time.monotonic() - started_at) * 1000)
        job.error_message = None
        _checkpoint(db, job.id, "render_completed", output_asset_id=str(asset_id))
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        if uploaded:
            try:
                delete_asset(s3=s3, bucket=os.environ["S3_BUCKET"], object_key=object_key)
            except Exception:
                logger.exception("Animation asset cleanup failed | asset_id=%s", asset_id)
        logger.exception("Animation render storage failed | job_id=%s", job_id)
        job.status = "failed"
        job.error_message = "Animation output could not be saved to project storage."
        _checkpoint(db, job.id, "storage_failed", error=job.error_message)
        db.commit()
        raise HTTPException(
            status_code=503,
            detail="Animation was rendered but could not be saved to project storage.",
        ) from exc
