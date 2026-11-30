import logging
import uuid
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import AIUsageLog, Project
from app.schemas import AITestRequest, AITestResponse, AIUsageRead, AIUsageSummaryRead
from app.services.ai.base import AIProviderError
from app.services.ai.budget import AIBudgetExceeded, finish_ai_request, reserve_ai_request
from app.services.ai.factory import get_ai_provider
from app.services.ai.usage import record_ai_attempts

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post(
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

@router.get(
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

@router.get(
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
