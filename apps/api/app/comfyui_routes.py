import io
import json
import logging
import os
import uuid
from pathlib import PurePosixPath
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.comfyui_model import ComfyUIJob
from app.models import Asset, Project
from app.schemas import AssetRead
from app.services.comfyui import (
    ComfyUIError,
    check_connection,
    download_job_image,
    get_job,
    queue_workflow,
)
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ComfyUI"])


class WorkflowRequest(BaseModel):
    """ComfyUI API-format workflow, exported with File > Export (API)."""

    project_id: uuid.UUID
    workflow: dict[str, Any] = Field(min_length=1, max_length=500)

    @field_validator("workflow")
    @classmethod
    def validate_api_workflow(cls, workflow: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(workflow)) > 2_000_000:
            raise ValueError("Workflow JSON cannot exceed 2 MB.")
        for node_id, node in workflow.items():
            if not isinstance(node, dict) or not isinstance(node.get("class_type"), str):
                raise ValueError(f"Workflow node {node_id} must include class_type.")
            if not isinstance(node.get("inputs"), dict):
                raise ValueError(f"Workflow node {node_id} must include an inputs object.")
        return workflow


class WorkflowQueued(BaseModel):
    prompt_id: str
    number: int | float | None = None


class ComfyJobRead(BaseModel):
    prompt_id: str
    project_id: uuid.UUID
    status: str
    completed: bool
    outputs: dict[str, Any]


class SaveComfyImageRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=80)
    image_index: int = Field(default=0, ge=0, le=100)


def _raise_comfy_error(exc: ComfyUIError) -> None:
    logger.warning("ComfyUI request failed | status=%s", exc.status_code)
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/health/comfyui")
def comfyui_health():
    try:
        return check_connection()
    except ComfyUIError as exc:
        _raise_comfy_error(exc)


@router.post("/api/v1/comfyui/workflows", response_model=WorkflowQueued, status_code=202)
def submit_workflow(payload: WorkflowRequest, db: Session = Depends(get_db)):
    if db.get(Project, payload.project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    try:
        queued = queue_workflow(payload.workflow)
    except ComfyUIError as exc:
        _raise_comfy_error(exc)

    job = ComfyUIJob(prompt_id=queued["prompt_id"], project_id=payload.project_id)
    try:
        db.add(job)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("ComfyUI job persistence failed | prompt_id=%s", queued["prompt_id"])
        raise HTTPException(
            status_code=503,
            detail="Workflow was queued but its project record could not be saved.",
        ) from exc
    return queued


@router.get("/api/v1/comfyui/jobs/{prompt_id}", response_model=ComfyJobRead)
def read_comfyui_job(prompt_id: str, db: Session = Depends(get_db)):
    job_record = db.get(ComfyUIJob, prompt_id)
    if job_record is None:
        raise HTTPException(status_code=404, detail="ComfyUI job not found.")
    try:
        job = get_job(prompt_id)
    except ComfyUIError as exc:
        _raise_comfy_error(exc)
    job_record.status = job["status"]
    db.commit()
    return {**job, "project_id": job_record.project_id}


@router.post(
    "/api/v1/projects/{project_id}/comfyui/jobs/{prompt_id}/assets",
    response_model=AssetRead,
    status_code=201,
)
def save_comfyui_image_as_asset(
    project_id: uuid.UUID,
    prompt_id: str,
    payload: SaveComfyImageRequest,
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    job_record = db.get(ComfyUIJob, prompt_id)
    if job_record is None or job_record.project_id != project_id:
        raise HTTPException(status_code=404, detail="ComfyUI job not found for this project.")

    try:
        image_bytes, original_name, content_type = download_job_image(
            prompt_id,
            node_id=payload.node_id,
            image_index=payload.image_index,
        )
    except ComfyUIError as exc:
        _raise_comfy_error(exc)

    asset_id = uuid.uuid4()
    original_path = PurePosixPath(original_name)
    extension = original_path.suffix.lower()
    safe_name = f"{original_path.stem[:180]}{extension}"
    file_name = f"comfyui_{prompt_id[:8]}_{safe_name}"
    object_key = f"projects/{project_id}/assets/{asset_id}{extension}"
    bucket = os.getenv("S3_BUCKET")
    if not bucket:
        raise HTTPException(status_code=503, detail="Project object storage is not configured.")
    s3 = None
    uploaded = False

    try:
        s3 = get_s3_client()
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
        db.add(asset)
        db.commit()
        db.refresh(asset)
        return asset
    except Exception as exc:
        db.rollback()
        if uploaded and s3 is not None:
            try:
                delete_asset(s3=s3, bucket=bucket, object_key=object_key)
            except Exception:
                logger.exception("ComfyUI asset cleanup failed | asset_id=%s", asset_id)
        logger.exception("ComfyUI asset persistence failed | asset_id=%s", asset_id)
        raise HTTPException(
            status_code=503,
            detail="Unable to save ComfyUI output to project storage.",
        ) from exc
