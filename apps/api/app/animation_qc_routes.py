import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.animation_model import AnimationJob, AnimationJobCheckpoint, AnimationQCReport
from app.animation_schemas import AnimationQCReportRead
from app.database import get_db
from app.services.animation.worker import (
    AnimationWorkerError,
    inspect_animation,
    worker_available,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Animation QC"])


@router.post(
    "/api/v1/animation-jobs/{job_id}/qc",
    response_model=AnimationQCReportRead,
    status_code=201,
)
async def inspect_animation_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.get(AnimationJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    if job.status != "completed" or job.output_asset_id is None:
        raise HTTPException(status_code=409, detail="Only completed renders can enter QC.")
    if not worker_available():
        raise HTTPException(status_code=503, detail="Animation QC worker is not running.")

    try:
        result = await asyncio.to_thread(
            inspect_animation,
            str(job.project_id),
            str(job.output_asset_id),
            job.manifest,
        )
    except AnimationWorkerError as exc:
        db.add(
            AnimationJobCheckpoint(
                animation_job_id=job.id,
                event_type="qc_unavailable",
                details={"error": str(exc)},
            )
        )
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    report = AnimationQCReport(
        id=uuid.uuid4(),
        animation_job_id=job.id,
        asset_id=job.output_asset_id,
        status="passed" if result["passed"] else "failed",
        checks=result["checks"],
    )
    db.add(report)
    db.add(
        AnimationJobCheckpoint(
            animation_job_id=job.id,
            event_type="qc_passed" if result["passed"] else "qc_failed",
            details={"report_id": str(report.id)},
        )
    )
    try:
        db.commit()
        db.refresh(report)
        return report
    except Exception as exc:
        db.rollback()
        logger.exception("Animation QC report could not be saved | job_id=%s", job_id)
        raise HTTPException(status_code=503, detail="Animation QC report could not be saved.") from exc


@router.get(
    "/api/v1/animation-jobs/{job_id}/qc-reports",
    response_model=list[AnimationQCReportRead],
)
def list_animation_qc_reports(job_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(AnimationJob, job_id) is None:
        raise HTTPException(status_code=404, detail="Animation job not found.")
    return (
        db.query(AnimationQCReport)
        .filter(AnimationQCReport.animation_job_id == job_id)
        .order_by(AnimationQCReport.created_at.desc())
        .limit(50)
        .all()
    )
