import logging
import os
import uuid
from pathlib import PurePosixPath
from urllib.parse import quote
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Asset, Project
from app.schemas import AssetRead
from app.storage import delete_asset, download_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post(
    "/api/v1/projects/{project_id}/assets",
    response_model=AssetRead,
    status_code=201,
)
def upload_project_asset(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    if not file.filename:
        raise HTTPException(
            status_code=400,
            detail="Filename is required",
        )

    # Normalize filename to avoid path traversal.
    normalized_name = file.filename.replace("\\", "/")
    file_name = PurePosixPath(normalized_name).name

    if not file_name or len(file_name) > 255:
        raise HTTPException(
            status_code=400,
            detail="Invalid filename",
        )

    content_type = (
        file.content_type or "application/octet-stream"
    )

    # Determine file size.
    file.file.seek(0, 2)
    size_bytes = file.file.tell()
    file.file.seek(0)

    asset_id = uuid.uuid4()

    extension = PurePosixPath(file_name).suffix.lower()

    object_key = (
        f"projects/{project_id}/assets/"
        f"{asset_id}{extension}"
    )

    bucket = os.environ["S3_BUCKET"]
    s3 = get_s3_client()

    uploaded = False

    try:
        upload_asset(
            s3=s3,
            bucket=bucket,
            object_key=object_key,
            file_obj=file.file,
            content_type=content_type,
        )

        uploaded = True

        asset = Asset(
            id=asset_id,
            project_id=project_id,
            file_name=file_name,
            object_key=object_key,
            content_type=content_type,
            size_bytes=size_bytes,
        )

        db.add(asset)
        db.commit()
        db.refresh(asset)

        return asset

    except Exception as exc:
        db.rollback()

        if uploaded:
            try:
                delete_asset(
                    s3=s3,
                    bucket=bucket,
                    object_key=object_key,
                )
            except Exception:
                pass

        raise HTTPException(
            status_code=503,
            detail="Asset upload failed. Check database and RustFS.",
        ) from exc

@router.get(
    "/api/v1/projects/{project_id}/assets",
    response_model=list[AssetRead],
)
def list_project_assets(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    return db.query(Asset).filter(
        Asset.project_id == project_id
    ).order_by(
        Asset.created_at.desc()
    ).all()

@router.get(
    "/api/v1/assets/{asset_id}/download",
)
def download_project_asset(
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    asset = db.get(Asset, asset_id)

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Asset not found",
        )

    try:
        s3 = get_s3_client()

        result = download_asset(
            s3=s3,
            bucket=os.environ["S3_BUCKET"],
            object_key=asset.object_key,
        )

        filename = quote(asset.file_name)

        return StreamingResponse(
            result["Body"].iter_chunks(
                chunk_size=1024 * 1024,
            ),
            media_type=asset.content_type,
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{filename}"
                ),
                "Content-Length": str(asset.size_bytes),
            },
        )

    except (BotoCoreError, ClientError):
        raise HTTPException(
            status_code=503,
            detail="Asset download failed",
        )

@router.delete(
    "/api/v1/assets/{asset_id}",
    status_code=204,
    response_class=Response,
)
def delete_project_asset(
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    asset = db.get(Asset, asset_id)

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Asset not found",
        )

    try:
        s3 = get_s3_client()

        delete_asset(
            s3=s3,
            bucket=os.environ["S3_BUCKET"],
            object_key=asset.object_key,
        )

        db.delete(asset)
        db.commit()

        return Response(status_code=204)

    except Exception as exc:
        db.rollback()

        raise HTTPException(
            status_code=503,
            detail="Asset deletion failed",
        ) from exc
