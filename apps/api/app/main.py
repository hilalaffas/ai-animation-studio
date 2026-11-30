
import logging
from contextlib import asynccontextmanager
import os
import uuid
from datetime import datetime, timedelta, timezone

from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    Response,
    UploadFile,
    File,
)

from fastapi import Query
from fastapi.responses import StreamingResponse

from sqlalchemy import text, case, func
from sqlalchemy.orm import Session

from botocore.exceptions import BotoCoreError, ClientError

from app.database import Base, engine, get_db
from app.models import Project, Task, Asset, AIUsageLog

from app.schemas import (
    ProjectCreate,
    ProjectRead,
    TaskCreate,
    TaskRead,
    TaskUpdate,
    AssetRead,
)

from app.schemas import AITestRequest, AITestResponse, AIUsageRead, AIUsageSummaryRead
from app.services.ai.factory import get_ai_provider
from app.services.ai.base import AIProviderError
from app.services.ai.usage import record_ai_attempts
from app.services.ai.budget import (
    AIBudgetExceeded,
    reserve_ai_request,
    finish_ai_request,
)

from app.storage import (
    get_s3_client,
    create_project_prefixes,
    delete_project_prefixes,
    upload_asset,
    download_asset,
    delete_asset,
    check_storage_connection,
)


from app.models import CreativeBrief
from app.schemas import CreativeBriefCreate, CreativeBriefRead
from app.services.ai.creative_director import create_creative_brief

from app.services.ai.budget import AIBudgetExceeded

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Local development bootstrap only.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="AI Animation Studio API",
    description="Core backend for AI Animation Studio",
    version="0.4.0",
    lifespan=lifespan,
)
from app.creative_director_routes import router as creative_director_router
app.include_router(creative_director_router)
from app.storyboard_routes import router as storyboard_router
app.include_router(storyboard_router)


# ==========================================
# ROOT
# ==========================================

@app.get("/")
def root():
    return {
        "name": "AI Animation Studio API",
        "version": "0.4.0",
        "status": "running",
    }


# ==========================================
# HEALTH CHECK
# ==========================================

@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))

        return {
            "status": "ok",
            "database": "connected",
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        )


@app.get("/health/storage")
def storage_health():
    try:
        return check_storage_connection()

    except (BotoCoreError, ClientError, KeyError):
        raise HTTPException(
            status_code=503,
            detail="RustFS connection failed",
        )


# ==========================================
# PROJECT MANAGEMENT
# ==========================================

@app.post(
    "/api/v1/projects",
    response_model=ProjectRead,
    status_code=201,
)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
):
    project = Project(
        name=payload.name,
        description=payload.description,
    )

    s3 = None
    project_flushed = False

    try:
        db.add(project)
        db.flush()
        project_flushed = True

        s3 = get_s3_client()
        bucket = os.environ["S3_BUCKET"]

        create_project_prefixes(
            s3=s3,
            bucket=bucket,
            project_id=str(project.id),
        )

        db.commit()
        db.refresh(project)

        return project

    except Exception as exc:
        db.rollback()

        if s3 is not None and project_flushed:
            try:
                delete_project_prefixes(
                    s3=s3,
                    bucket=os.environ["S3_BUCKET"],
                    project_id=str(project.id),
                )
            except Exception:
                pass

        raise HTTPException(
            status_code=503,
            detail="Project creation failed. Check database and RustFS.",
        ) from exc


@app.get(
    "/api/v1/projects",
    response_model=list[ProjectRead],
)
def list_projects(db: Session = Depends(get_db)):
    return db.query(Project).order_by(
        Project.created_at.desc()
    ).all()


# ==========================================
# TASK MANAGEMENT
# ==========================================

@app.post(
    "/api/v1/projects/{project_id}/tasks",
    response_model=TaskRead,
    status_code=201,
)
def create_task(
    project_id: uuid.UUID,
    payload: TaskCreate,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    task = Task(
        project_id=project_id,
        title=payload.title,
        description=payload.description,
    )

    db.add(task)
    db.commit()
    db.refresh(task)

    return task


@app.get(
    "/api/v1/projects/{project_id}/tasks",
    response_model=list[TaskRead],
)
def list_project_tasks(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    return db.query(Task).filter(
        Task.project_id == project_id
    ).order_by(
        Task.created_at.desc()
    ).all()


@app.get(
    "/api/v1/tasks/{task_id}",
    response_model=TaskRead,
)
def get_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    return task


@app.patch(
    "/api/v1/tasks/{task_id}",
    response_model=TaskRead,
)
def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    updates = payload.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No update data provided",
        )

    if "title" in updates and updates["title"] is None:
        raise HTTPException(
            status_code=422,
            detail="Task title cannot be null",
        )

    if "status" in updates and updates["status"] is None:
        raise HTTPException(
            status_code=422,
            detail="Task status cannot be null",
        )

    for field, value in updates.items():
        setattr(task, field, value)

    db.commit()
    db.refresh(task)

    return task


@app.delete(
    "/api/v1/tasks/{task_id}",
    status_code=204,
    response_class=Response,
)
def delete_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    db.delete(task)
    db.commit()

    return Response(status_code=204)


# ==========================================
# ASSET MANAGEMENT
# ==========================================

@app.post(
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


@app.get(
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


@app.get(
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


@app.delete(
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


# ==========================================
# AI / PROVIDER TEST
# ==========================================

@app.post(
    "/api/v1/ai/test",
    response_model=AITestResponse,
)
async def test_gemini(
    payload: AITestRequest,
    db: Session = Depends(get_db),
):
    request_id = uuid.uuid4()

    if payload.project_id is not None:
        project = db.get(Project, payload.project_id)

        if project is None:
            raise HTTPException(
                status_code=404,
                detail="Project not found.",
            )

    # Step 1: Reserve budget before calling the AI provider.
    try:
        reserve_ai_request(
            db,
            request_id=request_id,
            project_id=payload.project_id,
            prompt=payload.prompt,
        )

    except AIBudgetExceeded as exc:
        headers = (
            {"Retry-After": str(exc.retry_after)}
            if exc.retry_after is not None
            else None
        )

        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers=headers,
        ) from exc

    except Exception as exc:
        db.rollback()

        logger.exception(
            "AI budget reservation failed | request_id=%s",
            request_id,
        )

        raise HTTPException(
            status_code=503,
            detail="AI budget service is temporarily unavailable.",
        ) from exc

    # Helpers for finalizing the request ledger.
    def save_attempts(attempts):
        try:
            record_ai_attempts(
                db,
                attempts=attempts,
                request_id=request_id,
                project_id=payload.project_id,
            )
        except Exception:
            logger.exception(
                "AI usage logging failed | request_id=%s",
                request_id,
            )

    def close_ledger(status, attempts):
        known_tokens = [
            attempt.total_tokens
            for attempt in attempts
            if attempt.total_tokens is not None
        ]

        actual_tokens = (
            sum(known_tokens)
            if known_tokens
            else None
        )

        try:
            finish_ai_request(
                db,
                request_id=request_id,
                status=status,
                total_tokens=actual_tokens,
            )
        except Exception:
            logger.exception(
                "AI request ledger finalization failed | request_id=%s",
                request_id,
            )

    # Step 2: Execute AI generation.
    try:
        result = await get_ai_provider().generate_with_usage(
            payload.prompt
        )

        attempts = result.attempts or (result.usage,)

        save_attempts(attempts)
        close_ledger("success", attempts)

        return AITestResponse(
            success=True,
            response=result.text,
            request_id=request_id,
        )

    except AIProviderError as exc:
        attempts = exc.attempts

        save_attempts(attempts)

        final_status = (
            "timeout"
            if attempts and all(
                attempt.status == "timeout"
                for attempt in attempts
            )
            else "failed"
        )

        close_ledger(final_status, attempts)

        logger.exception(
            "AI provider request failed | request_id=%s",
            request_id,
        )

        raise HTTPException(
            status_code=502,
            detail="AI provider request failed. Check API logs.",
        ) from exc

    except ValueError as exc:
        close_ledger("failed", ())

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        close_ledger("failed", ())

        logger.exception(
            "AI provider request failed | request_id=%s",
            request_id,
        )

        raise HTTPException(
            status_code=502,
            detail="AI provider request failed. Check API logs.",
        ) from exc
# ==========================================
# AI USAGE MANAGEMENT
# ==========================================

@app.get(
    "/api/v1/ai/usage",
    response_model=list[AIUsageRead],
)
def list_ai_usage(
    project_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = db.query(AIUsageLog)

    if project_id is not None:
        query = query.filter(
            AIUsageLog.project_id == project_id
        )

    return (
        query
        .order_by(AIUsageLog.created_at.desc())
        .limit(limit)
        .all()
    )


# ==========================================
# AI USAGE SUMMARY
# ==========================================

@app.get(
    "/api/v1/ai/usage/summary",
    response_model=AIUsageSummaryRead,
)
def get_ai_usage_summary(
    project_id: uuid.UUID | None = None,
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    start_time = datetime.now(timezone.utc) - timedelta(days=days)

    query = db.query(AIUsageLog).filter(
        AIUsageLog.created_at >= start_time
    )

    if project_id is not None:
        query = query.filter(
            AIUsageLog.project_id == project_id
        )

    aggregate = query.with_entities(
        func.count(AIUsageLog.id).label("total_attempts"),
        func.sum(
            case((AIUsageLog.status == "success", 1), else_=0)
        ).label("success_attempts"),
        func.sum(
            case((AIUsageLog.status == "failed", 1), else_=0)
        ).label("failed_attempts"),
        func.sum(
            case((AIUsageLog.status == "timeout", 1), else_=0)
        ).label("timeout_attempts"),
        func.count(AIUsageLog.total_tokens).label(
            "token_reported_attempts"
        ),
        func.sum(AIUsageLog.input_tokens).label("input_tokens"),
        func.sum(AIUsageLog.output_tokens).label("output_tokens"),
        func.sum(AIUsageLog.total_tokens).label("total_tokens"),
        func.sum(AIUsageLog.estimated_cost_usd).label(
            "estimated_cost_usd"
        ),
        func.avg(AIUsageLog.duration_ms).label(
            "average_duration_ms"
        ),
    ).one()

    rows = query.with_entities(
        AIUsageLog.provider,
        AIUsageLog.model,
        func.count(AIUsageLog.id).label("total_attempts"),
        func.sum(
            case((AIUsageLog.status == "success", 1), else_=0)
        ).label("success_attempts"),
        func.sum(
            case((AIUsageLog.status == "failed", 1), else_=0)
        ).label("failed_attempts"),
        func.sum(
            case((AIUsageLog.status == "timeout", 1), else_=0)
        ).label("timeout_attempts"),
        func.count(AIUsageLog.total_tokens).label(
            "token_reported_attempts"
        ),
        func.sum(AIUsageLog.input_tokens).label("input_tokens"),
        func.sum(AIUsageLog.output_tokens).label("output_tokens"),
        func.sum(AIUsageLog.total_tokens).label("total_tokens"),
        func.sum(AIUsageLog.estimated_cost_usd).label(
            "estimated_cost_usd"
        ),
        func.avg(AIUsageLog.duration_ms).label(
            "average_duration_ms"
        ),
    ).group_by(
        AIUsageLog.provider,
        AIUsageLog.model,
    ).order_by(
        AIUsageLog.provider,
        AIUsageLog.model,
    ).all()

    def as_int(value):
        return int(value) if value is not None else None

    def as_count(value):
        return int(value or 0)

    breakdown = []

    for row in rows:
        breakdown.append({
            "provider": row.provider,
            "model": row.model,
            "total_attempts": as_count(row.total_attempts),
            "success_attempts": as_count(row.success_attempts),
            "failed_attempts": as_count(row.failed_attempts),
            "timeout_attempts": as_count(row.timeout_attempts),
            "token_reported_attempts": as_count(
                row.token_reported_attempts
            ),
            "input_tokens": as_int(row.input_tokens),
            "output_tokens": as_int(row.output_tokens),
            "total_tokens": as_int(row.total_tokens),
            "estimated_cost_usd": row.estimated_cost_usd,
            "average_duration_ms": int(
                round(float(row.average_duration_ms or 0))
            ),
        })

    return {
        "period_days": days,
        "total_attempts": as_count(aggregate.total_attempts),
        "success_attempts": as_count(aggregate.success_attempts),
        "failed_attempts": as_count(aggregate.failed_attempts),
        "timeout_attempts": as_count(aggregate.timeout_attempts),
        "token_reported_attempts": as_count(
            aggregate.token_reported_attempts
        ),
        "input_tokens": as_int(aggregate.input_tokens),
        "output_tokens": as_int(aggregate.output_tokens),
        "total_tokens": as_int(aggregate.total_tokens),
        "estimated_cost_usd": aggregate.estimated_cost_usd,
        "average_duration_ms": int(
            round(float(aggregate.average_duration_ms or 0))
        ),
        "by_model": breakdown,
    }   




