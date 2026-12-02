import asyncio
import logging
import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.animation_model import AnimationJob, AnimationQCReport
from app.approval_policy import auto_approve_pending
from app.asset_approval_model import AssetApproval
from app.database import get_db
from app.episode_model import Episode, EpisodeApproval, EpisodeQCReport
from app.episode_schemas import (
    EpisodeApprovalCreate,
    EpisodeApprovalRead,
    EpisodeCreate,
    EpisodeQCReportRead,
    EpisodeRead,
)
from app.models import Asset, Project
from app.services.animation.limits import episode_duration_limits
from app.services.animation.worker import (
    AnimationWorkerError,
    assemble_episode,
    inspect_animation,
    worker_available,
)
from app.storage import delete_asset, get_s3_client, upload_asset

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Episodes"])


def _latest_asset_decisions(db: Session, project_id: uuid.UUID, asset_ids: set[uuid.UUID]):
    approvals = (
        db.query(AssetApproval)
        .filter(
            AssetApproval.project_id == project_id,
            AssetApproval.asset_id.in_(asset_ids),
        )
        .order_by(AssetApproval.created_at.desc(), AssetApproval.id.desc())
        .all()
    )
    latest = {}
    for approval in approvals:
        latest.setdefault(approval.asset_id, approval)
    return latest


def _scene_manifest(db: Session, project_id: uuid.UUID, job_ids: list[uuid.UUID]):
    if len(job_ids) != len(set(job_ids)):
        raise HTTPException(status_code=422, detail="An episode cannot include a scene twice.")
    jobs = (
        db.query(AnimationJob)
        .filter(AnimationJob.project_id == project_id, AnimationJob.id.in_(job_ids))
        .all()
    )
    by_id = {job.id: job for job in jobs}
    if set(job_ids) != set(by_id):
        raise HTTPException(status_code=404, detail="One or more scenes are not in this project.")

    scenes = []
    scene_asset_ids = set()
    duration = 0.0
    frame_rates = {int(by_id[job_id].manifest["fps"]) for job_id in job_ids}
    if len(frame_rates) != 1:
        raise HTTPException(status_code=422, detail="All episode scenes must use the same frame rate.")
    for job_id in job_ids:
        job = by_id[job_id]
        if job.status != "completed" or not job.output_asset_id:
            raise HTTPException(status_code=409, detail="Every episode scene must be rendered.")
        latest_qc = (
            db.query(AnimationQCReport)
            .filter(
                AnimationQCReport.animation_job_id == job.id,
                AnimationQCReport.asset_id == job.output_asset_id,
            )
            .order_by(AnimationQCReport.created_at.desc())
            .first()
        )
        if latest_qc is None or latest_qc.status != "passed":
            raise HTTPException(status_code=409, detail="Every episode scene needs a passing QC report.")
        manifest = job.manifest
        frames = int(manifest["duration_frames"])
        fps = int(manifest["fps"])
        duration += frames / fps
        scene_asset_ids.add(job.output_asset_id)
        scenes.append(
            {
                "job_id": str(job.id),
                "asset_id": str(job.output_asset_id),
                "duration_frames": frames,
                "width": int(manifest["width"]),
                "height": int(manifest["height"]),
                "fps": fps,
            }
        )
    min_seconds, max_seconds = episode_duration_limits()
    if duration < min_seconds or duration > max_seconds:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Episode duration must total {min_seconds:g} to {max_seconds:g} seconds "
                "(EPISODE_MIN_SECONDS / EPISODE_MAX_SECONDS) before assembly."
            ),
        )
    auto_approve_pending(db, project_id, scene_asset_ids)
    latest = _latest_asset_decisions(db, project_id, scene_asset_ids)
    if any(latest.get(asset_id) is None or latest[asset_id].status != "approved" for asset_id in scene_asset_ids):
        raise HTTPException(
            status_code=409,
            detail="Every scene render must have a current approved asset decision before episode assembly.",
        )
    return scenes, duration


@router.post(
    "/api/v1/projects/{project_id}/episodes",
    response_model=EpisodeRead,
    status_code=201,
)
def create_episode(project_id: uuid.UUID, payload: EpisodeCreate, db: Session = Depends(get_db)):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    scenes, duration = _scene_manifest(db, project_id, payload.animation_job_ids)
    fps = scenes[0]["fps"]
    episode = Episode(
        project_id=project_id,
        title=payload.title.strip(),
        status="queued",
        manifest={
            "scenes": scenes,
            "duration_seconds": round(duration, 3),
            "width": scenes[0]["width"],
            "height": scenes[0]["height"],
            "fps": fps,
            "duration_frames": round(duration * fps),
            "expected_audio": True,
        },
    )
    db.add(episode)
    try:
        db.commit()
        db.refresh(episode)
        return episode
    except Exception as exc:
        db.rollback()
        logger.exception("Episode creation failed | project_id=%s", project_id)
        raise HTTPException(status_code=503, detail="Episode could not be saved.") from exc


@router.get(
    "/api/v1/projects/{project_id}/episodes",
    response_model=list[EpisodeRead],
)
def list_episodes(
    project_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return (
        db.query(Episode)
        .filter(Episode.project_id == project_id)
        .order_by(Episode.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/api/v1/episodes/{episode_id}", response_model=EpisodeRead)
def get_episode(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    return episode


@router.post("/api/v1/episodes/{episode_id}/assemble", response_model=EpisodeRead)
async def assemble_project_episode(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    episode = db.query(Episode).filter(Episode.id == episode_id).with_for_update().first()
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    if episode.status != "queued":
        raise HTTPException(status_code=409, detail=f"Episode is already {episode.status}.")
    if not os.getenv("S3_BUCKET"):
        raise HTTPException(status_code=503, detail="Project object storage is not configured.")
    if not worker_available():
        raise HTTPException(status_code=503, detail="Animation worker is not running.")

    scene_ids = [uuid.UUID(scene["job_id"]) for scene in episode.manifest["scenes"]]
    scenes, _ = _scene_manifest(db, episode.project_id, scene_ids)
    episode.status = "assembling"
    episode.error_message = None
    db.commit()
    try:
        output_file, size_bytes = await asyncio.to_thread(
            assemble_episode, str(episode.project_id), scenes
        )
    except AnimationWorkerError as exc:
        episode.status = "failed"
        episode.error_message = str(exc)
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        episode.status = "failed"
        episode.error_message = "Unexpected episode assembly failure."
        db.commit()
        logger.exception("Episode assembly failed | episode_id=%s", episode_id)
        raise HTTPException(status_code=502, detail=episode.error_message) from exc

    asset_id = uuid.uuid4()
    object_key = f"projects/{episode.project_id}/assets/{asset_id}.mp4"
    uploaded = False
    try:
        s3 = get_s3_client()
        upload_asset(
            s3=s3,
            bucket=os.environ["S3_BUCKET"],
            object_key=object_key,
            file_obj=output_file,
            content_type="video/mp4",
        )
        uploaded = True
        db.add(
            Asset(
                id=asset_id,
                project_id=episode.project_id,
                file_name=f"episode_{episode.id.hex[:12]}.mp4",
                object_key=object_key,
                content_type="video/mp4",
                size_bytes=size_bytes,
            )
        )
        db.flush()  # the asset row must exist before episodes.output_asset_id references it
        episode.output_asset_id = asset_id
        episode.status = "pending_approval"
        episode.error_message = None
        db.commit()
        db.refresh(episode)
        output_file.close()
        return episode
    except Exception as exc:
        db.rollback()
        output_file.close()
        if uploaded:
            try:
                delete_asset(
                    s3=get_s3_client(),
                    bucket=os.environ["S3_BUCKET"],
                    object_key=object_key,
                )
            except Exception:
                logger.exception("Episode output cleanup failed | asset_id=%s", asset_id)
        episode.status = "failed"
        episode.error_message = "Episode output could not be saved to project storage."
        db.commit()
        logger.exception("Episode storage failed | episode_id=%s", episode_id)
        raise HTTPException(status_code=503, detail=episode.error_message) from exc


@router.post(
    "/api/v1/episodes/{episode_id}/qc",
    response_model=EpisodeQCReportRead,
    status_code=201,
)
async def inspect_episode(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    if episode.status != "pending_approval" or episode.output_asset_id is None:
        raise HTTPException(status_code=409, detail="Only assembled episodes can enter QC.")
    try:
        result = await asyncio.to_thread(
            inspect_animation,
            str(episode.project_id),
            str(episode.output_asset_id),
            episode.manifest,
        )
    except AnimationWorkerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    report = EpisodeQCReport(
        episode_id=episode.id,
        asset_id=episode.output_asset_id,
        status="passed" if result["passed"] else "failed",
        checks=result["checks"],
    )
    db.add(report)
    try:
        db.commit()
        db.refresh(report)
        return report
    except Exception as exc:
        db.rollback()
        logger.exception("Episode QC report could not be saved | episode_id=%s", episode_id)
        raise HTTPException(status_code=503, detail="Episode QC report could not be saved.") from exc


@router.get(
    "/api/v1/episodes/{episode_id}/qc-reports",
    response_model=list[EpisodeQCReportRead],
)
def list_episode_qc_reports(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(Episode, episode_id) is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    return (
        db.query(EpisodeQCReport)
        .filter(EpisodeQCReport.episode_id == episode_id)
        .order_by(EpisodeQCReport.created_at.desc())
        .limit(50)
        .all()
    )


@router.post(
    "/api/v1/episodes/{episode_id}/approvals",
    response_model=EpisodeApprovalRead,
    status_code=201,
)
def decide_episode_approval(
    episode_id: uuid.UUID,
    payload: EpisodeApprovalCreate,
    db: Session = Depends(get_db),
):
    episode = db.get(Episode, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    if episode.status != "pending_approval" or episode.output_asset_id is None:
        raise HTTPException(status_code=409, detail="Episode is not awaiting final approval.")
    latest_qc = (
        db.query(EpisodeQCReport)
        .filter(
            EpisodeQCReport.episode_id == episode.id,
            EpisodeQCReport.asset_id == episode.output_asset_id,
        )
        .order_by(EpisodeQCReport.created_at.desc())
        .first()
    )
    if latest_qc is None or latest_qc.status != "passed":
        raise HTTPException(status_code=409, detail="Episode needs a passing QC report before approval.")
    decision = EpisodeApproval(
        episode_id=episode.id,
        decision=payload.decision,
        comment=payload.comment.strip() if payload.comment and payload.comment.strip() else None,
        reviewer_label=payload.reviewer_label.strip() if payload.reviewer_label and payload.reviewer_label.strip() else None,
    )
    episode.status = payload.decision
    db.add(decision)
    db.add(
        AssetApproval(
            project_id=episode.project_id,
            asset_id=episode.output_asset_id,
            status=payload.decision,
            comment=decision.comment,
            reviewer_label=decision.reviewer_label,
        )
    )
    try:
        db.commit()
        db.refresh(decision)
        return decision
    except Exception as exc:
        db.rollback()
        logger.exception("Final episode approval could not be saved | episode_id=%s", episode_id)
        raise HTTPException(status_code=503, detail="Final episode approval could not be saved.") from exc


@router.get(
    "/api/v1/episodes/{episode_id}/approvals",
    response_model=list[EpisodeApprovalRead],
)
def list_episode_approval_history(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(Episode, episode_id) is None:
        raise HTTPException(status_code=404, detail="Episode not found.")
    return (
        db.query(EpisodeApproval)
        .filter(EpisodeApproval.episode_id == episode_id)
        .order_by(EpisodeApproval.created_at.desc())
        .limit(100)
        .all()
    )
