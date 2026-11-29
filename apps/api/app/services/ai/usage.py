import uuid

from sqlalchemy.orm import Session

from app.models import AIUsageLog


def record_ai_attempts(
    db: Session,
    *,
    attempts,
    request_id: uuid.UUID,
    project_id: uuid.UUID | None = None,
) -> list[AIUsageLog]:

    entries = []

    for attempt in attempts:
        entries.append(
            AIUsageLog(
                request_id=request_id,
                project_id=project_id,
                provider=attempt.provider,
                model=attempt.model,
                operation="text_generation",
                status=attempt.status,
                input_tokens=attempt.input_tokens,
                output_tokens=attempt.output_tokens,
                total_tokens=attempt.total_tokens,
                duration_ms=max(0, attempt.duration_ms),
                estimated_cost_usd=None,
                error_code=(
                    attempt.error_code[:50]
                    if attempt.error_code
                    else None
                ),
            )
        )

    if not entries:
        return []

    try:
        db.add_all(entries)
        db.commit()

        for entry in entries:
            db.refresh(entry)

        return entries

    except Exception:
        db.rollback()
        raise
