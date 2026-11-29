import os
import uuid

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, text
from sqlalchemy.orm import Session

from app.models import AIRequestUsage


def read_limit(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Konfigurasi {name} harus berupa integer."
        ) from exc

    if value < 1:
        raise RuntimeError(
            f"Konfigurasi {name} harus lebih besar dari nol."
        )

    return value


MAX_REQUESTS_PER_MINUTE = read_limit(
    "AI_MAX_REQUESTS_PER_MINUTE", 5
)

MAX_REQUESTS_PER_DAY = read_limit(
    "AI_MAX_REQUESTS_PER_DAY", 100
)

PROJECT_MAX_REQUESTS_PER_DAY = read_limit(
    "AI_PROJECT_MAX_REQUESTS_PER_DAY", 30
)

MONTHLY_TOKEN_LIMIT = read_limit(
    "AI_MONTHLY_TOKEN_LIMIT", 100000
)

MAX_OUTPUT_TOKENS = read_limit(
    "AI_MAX_OUTPUT_TOKENS", 2048
)

PENDING_REQUEST_TTL_SECONDS = 300

# Shared PostgreSQL advisory lock for request reservations.
BUDGET_LOCK_KEY = 741852963


class AIBudgetExceeded(Exception):
    def __init__(
        self,
        message: str,
        retry_after: int | None = None,
    ):
        super().__init__(message)
        self.retry_after = retry_after


def reserve_ai_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    project_id: uuid.UUID | None,
    prompt: str,
) -> AIRequestUsage:
    now = datetime.now(timezone.utc)

    minute_start = now - timedelta(minutes=1)
    day_start = now.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    month_start = now.replace(
        day=1,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    # Reserve output capacity plus a conservative input-size estimate.
    input_reservation = len(prompt.encode("utf-8"))
    reserved_tokens = MAX_OUTPUT_TOKENS + input_reservation

    try:
        # Serialize budget checks across concurrent API requests.
        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(CAST(:lock_key AS BIGINT))"
            ),
            {"lock_key": BUDGET_LOCK_KEY},
        )

        # Release reservations from requests abandoned by crashed workers.
        stale_cutoff = now - timedelta(
            seconds=PENDING_REQUEST_TTL_SECONDS
        )

        db.query(AIRequestUsage).filter(
            AIRequestUsage.status == "pending",
            AIRequestUsage.created_at < stale_cutoff,
        ).update(
            {
                "status": "timeout",
                "reserved_tokens": 0,
                "finished_at": now,
            },
            synchronize_session=False,
        )

        minute_count = db.query(
            func.count(AIRequestUsage.request_id)
        ).filter(
            AIRequestUsage.created_at >= minute_start,
        ).scalar() or 0

        if minute_count >= MAX_REQUESTS_PER_MINUTE:
            raise AIBudgetExceeded(
                "Batas request AI per menit telah tercapai.",
                retry_after=60,
            )

        daily_count = db.query(
            func.count(AIRequestUsage.request_id)
        ).filter(
            AIRequestUsage.created_at >= day_start,
        ).scalar() or 0

        if daily_count >= MAX_REQUESTS_PER_DAY:
            raise AIBudgetExceeded(
                "Batas request AI harian telah tercapai."
            )

        if project_id is not None:
            project_daily_count = db.query(
                func.count(AIRequestUsage.request_id)
            ).filter(
                AIRequestUsage.project_id == project_id,
                AIRequestUsage.created_at >= day_start,
            ).scalar() or 0

            if project_daily_count >= PROJECT_MAX_REQUESTS_PER_DAY:
                raise AIBudgetExceeded(
                    "Batas request AI harian untuk project ini telah tercapai."
                )

        monthly_usage_expression = case(
            (
                AIRequestUsage.total_tokens.is_(None),
                AIRequestUsage.reserved_tokens,
            ),
            else_=AIRequestUsage.total_tokens,
        )

        monthly_tokens = db.query(
            func.coalesce(
                func.sum(monthly_usage_expression),
                0,
            )
        ).filter(
            AIRequestUsage.created_at >= month_start,
        ).scalar() or 0

        if monthly_tokens + reserved_tokens > MONTHLY_TOKEN_LIMIT:
            raise AIBudgetExceeded(
                "Anggaran token AI bulanan tidak mencukupi."
            )

        request_entry = AIRequestUsage(
            request_id=request_id,
            project_id=project_id,
            status="pending",
            reserved_tokens=reserved_tokens,
        )

        db.add(request_entry)
        db.commit()
        db.refresh(request_entry)

        return request_entry

    except Exception:
        db.rollback()
        raise


def finish_ai_request(
    db: Session,
    *,
    request_id: uuid.UUID,
    status: str,
    total_tokens: int | None,
) -> None:
    if status not in {"success", "failed", "timeout"}:
        raise ValueError("Status AI request tidak valid.")

    if total_tokens is not None and total_tokens < 0:
        raise ValueError("Total token tidak boleh negatif.")

    try:
        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(CAST(:lock_key AS BIGINT))"
            ),
            {"lock_key": BUDGET_LOCK_KEY},
        )

        entry = db.get(AIRequestUsage, request_id)

        if entry is None:
            raise ValueError("AI request ledger tidak ditemukan.")

        if entry.status != "pending":
            raise ValueError(
                "AI request sudah pernah diselesaikan."
            )

        entry.status = status
        entry.total_tokens = total_tokens
        entry.finished_at = datetime.now(timezone.utc)

        db.commit()

    except Exception:
        db.rollback()
        raise


def get_budget_limits() -> dict:
    return {
        "requests_per_minute": MAX_REQUESTS_PER_MINUTE,
        "requests_per_day": MAX_REQUESTS_PER_DAY,
        "project_requests_per_day": PROJECT_MAX_REQUESTS_PER_DAY,
        "monthly_token_limit": MONTHLY_TOKEN_LIMIT,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
    }

