import asyncio
import base64
import logging
import os
import re
import time

from google import genai
from app.services.ai.budget import MAX_OUTPUT_TOKENS

from app.services.ai.base import (
    AIProviderError,
    AIResult,
    AIUsage,
)


logger = logging.getLogger(__name__)

PRIMARY_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-4-hydrogen",
)

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
]

MODELS_TO_TRY = list(dict.fromkeys(
    [PRIMARY_MODEL, *FALLBACK_MODELS]
))

FALLBACK_ERROR_CODES = {404, 429, 500, 503}

def _read_timeout(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Konfigurasi {name} harus berupa integer.") from exc

    if value < 1:
        raise RuntimeError(f"Konfigurasi {name} harus lebih besar dari nol.")

    return value


# Structured documents (storyboard, script) need far more than 12s/25s.
# Raise these in .env: GEMINI_MODEL_TIMEOUT_SECONDS / GEMINI_TOTAL_TIMEOUT_SECONDS.
MODEL_TIMEOUT_SECONDS = _read_timeout("GEMINI_MODEL_TIMEOUT_SECONDS", 12)
TOTAL_TIMEOUT_SECONDS = _read_timeout("GEMINI_TOTAL_TIMEOUT_SECONDS", 25)


def get_error_code(error: Exception) -> int | None:
    error_code = getattr(error, "code", None)

    if error_code is not None:
        try:
            return int(error_code)
        except (TypeError, ValueError):
            pass

    match = re.search(
        r"Error code:\s*(\d+)",
        str(error),
        re.IGNORECASE,
    )

    if match:
        return int(match.group(1))

    return None


def safe_token_count(value) -> int | None:
    if value is None:
        return None

    try:
        result = int(value)
        return result if result >= 0 else None
    except (TypeError, ValueError):
        return None


def _build_input(prompt: str, images: list[tuple[bytes, str]] | None):
    """Plain string for text-only calls; typed content blocks when images are attached."""
    if not images:
        return prompt
    blocks: list[dict] = [{"type": "text", "text": prompt}]
    for data, mime_type in images:
        blocks.append(
            {"type": "image", "data": base64.b64encode(data).decode("ascii"), "mime_type": mime_type}
        )
    return blocks


async def generate_response_with_usage(
    prompt: str, images: list[tuple[bytes, str]] | None = None
) -> AIResult:
    if not prompt or not prompt.strip():
        raise ValueError("Prompt tidak boleh kosong.")

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY belum tersedia.")

    client = genai.Client(api_key=api_key)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + TOTAL_TIMEOUT_SECONDS

    attempts: list[AIUsage] = []
    last_error = None

    try:
        for model_name in MODELS_TO_TRY:
            remaining = deadline - loop.time()

            if remaining <= 0:
                break

            timeout_seconds = min(
                MODEL_TIMEOUT_SECONDS,
                remaining,
            )

            started_at = time.perf_counter()

            try:
                generation_config = {
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                }

                if model_name == PRIMARY_MODEL:
                    generation_config["thinking_level"] = "high"

                async with asyncio.timeout(timeout_seconds):
                    interaction = await client.aio.interactions.create(
                        model=model_name,
                        input=_build_input(prompt, images),
                        generation_config=generation_config,
                    )

                duration_ms = int(
                    (time.perf_counter() - started_at) * 1000
                )

                result = interaction.output_text

                if not result or not result.strip():
                    last_error = RuntimeError(
                        f"Model {model_name} tidak menghasilkan teks."
                    )

                    attempts.append(
                        AIUsage(
                            provider="gemini",
                            model=model_name,
                            duration_ms=duration_ms,
                            status="failed",
                            error_code="empty_response",
                        )
                    )

                    logger.warning(
                        "Gemini menghasilkan teks kosong | model=%s",
                        model_name,
                    )
                    continue

                usage_data = getattr(interaction, "usage", None)

                input_tokens = safe_token_count(
                    getattr(usage_data, "total_input_tokens", None)
                )

                output_tokens = safe_token_count(
                    getattr(usage_data, "total_output_tokens", None)
                )

                total_tokens = safe_token_count(
                    getattr(usage_data, "total_tokens", None)
                )

                successful_usage = AIUsage(
                    provider="gemini",
                    model=model_name,
                    duration_ms=duration_ms,
                    status="success",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                )

                attempts.append(successful_usage)

                logger.info(
                    "Gemini berhasil | model=%s | duration=%.2fs | tokens=%s",
                    model_name,
                    duration_ms / 1000,
                    total_tokens,
                )

                return AIResult(
                    text=result,
                    usage=successful_usage,
                    attempts=tuple(attempts),
                )

            except TimeoutError as error:
                last_error = error

                duration_ms = int(
                    (time.perf_counter() - started_at) * 1000
                )

                attempts.append(
                    AIUsage(
                        provider="gemini",
                        model=model_name,
                        duration_ms=duration_ms,
                        status="timeout",
                        error_code="timeout",
                    )
                )

                logger.warning(
                    "Gemini timeout | model=%s | duration=%.2fs",
                    model_name,
                    duration_ms / 1000,
                )

            except Exception as error:
                last_error = error
                error_code = get_error_code(error)

                duration_ms = int(
                    (time.perf_counter() - started_at) * 1000
                )

                attempts.append(
                    AIUsage(
                        provider="gemini",
                        model=model_name,
                        duration_ms=duration_ms,
                        status="failed",
                        error_code=(
                            str(error_code)
                            if error_code is not None
                            else type(error).__name__
                        ),
                    )
                )

                if error_code not in FALLBACK_ERROR_CODES:
                    raise AIProviderError(
                        "Gemini gagal dengan error yang tidak dapat di-fallback.",
                        tuple(attempts),
                    ) from error

                logger.warning(
                    "Gemini gagal | model=%s | HTTP=%s | duration=%.2fs",
                    model_name,
                    error_code,
                    duration_ms / 1000,
                )

        raise AIProviderError(
            "Semua model Gemini gagal, timeout, atau tidak tersedia.",
            tuple(attempts),
        ) from last_error

    finally:
        try:
            await client.aio.aclose()
        except Exception:
            logger.exception("Gagal menutup koneksi Gemini client")


async def generate_response(prompt: str) -> str:
    result = await generate_response_with_usage(prompt)
    return result.text

