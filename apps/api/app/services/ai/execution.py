import logging
import uuid

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.services.ai.base import AIProviderError, AIResult
from app.services.ai.factory import get_ai_provider
from app.services.ai.budget import (
    reserve_ai_request,
    finish_ai_request,
)
from app.services.ai.usage import record_ai_attempts


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AIExecution:
    request_id: uuid.UUID
    result: AIResult


def _save_attempts(
    db: Session,
    request_id: uuid.UUID,
    project_id: uuid.UUID | None,
    attempts,
) -> None:
    try:
        if attempts:
            record_ai_attempts(
                db,
                attempts=attempts,
                request_id=request_id,
                project_id=project_id,
            )
    except Exception:
        logger.exception(
            "AI usage logging failed | request_id=%s",
            request_id,
        )


def _finish_request(
    db: Session,
    request_id: uuid.UUID,
    status: str,
    attempts,
) -> None:
    known_tokens = [
        item.total_tokens
        for item in attempts
        if item.total_tokens is not None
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
            "AI request finalization failed | request_id=%s",
            request_id,
        )


async def execute_ai_request(
    db: Session,
    *,
    prompt: str,
    project_id: uuid.UUID | None = None,
    images: list[tuple[bytes, str]] | None = None,
) -> AIExecution:
    request_id = uuid.uuid4()

    reserve_ai_request(
        db,
        request_id=request_id,
        project_id=project_id,
        prompt=prompt,
    )

    try:
        result = await get_ai_provider().generate_with_usage(prompt, images)

        attempts = result.attempts or (result.usage,)

        _save_attempts(
            db,
            request_id,
            project_id,
            attempts,
        )

        _finish_request(
            db,
            request_id,
            "success",
            attempts,
        )

        return AIExecution(
            request_id=request_id,
            result=result,
        )

    except AIProviderError as error:
        attempts = error.attempts

        _save_attempts(
            db,
            request_id,
            project_id,
            attempts,
        )

        final_status = (
            "timeout"
            if attempts and all(
                item.status == "timeout"
                for item in attempts
            )
            else "failed"
        )

        _finish_request(
            db,
            request_id,
            final_status,
            attempts,
        )

        raise

    except Exception:
        _finish_request(
            db,
            request_id,
            "failed",
            (),
        )
        raise
