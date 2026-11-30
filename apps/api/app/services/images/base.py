import os
from dataclasses import dataclass
from typing import Protocol

MAX_IMAGE_BYTES = 20 * 1024 * 1024

IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


@dataclass(frozen=True)
class ImageGenerationResult:
    image_bytes: bytes
    content_type: str
    provider: str
    model: str
    seed: int | None = None


class ImageProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class ImageProvider(Protocol):
    name: str

    async def generate(
        self,
        prompt: str,
        *,
        steps: int,
        seed: int | None,
        model: str | None = None,
    ) -> ImageGenerationResult: ...


def detect_image_type(data: bytes) -> str | None:
    """Return the content type from magic bytes, or None if the format is unsupported."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_model_list(raw: str) -> list[str]:
    """Split a comma-separated env value into an ordered, de-duplicated list."""
    models: list[str] = []
    for item in raw.split(","):
        item = item.strip()
        if item and item not in models:
            models.append(item)
    return models


def read_timeout_seconds(default: int = 120) -> int:
    """Read IMAGE_REQUEST_TIMEOUT_SECONDS (shared by all image providers)."""
    raw = os.getenv("IMAGE_REQUEST_TIMEOUT_SECONDS", str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ImageProviderError(
            "IMAGE_REQUEST_TIMEOUT_SECONDS must be an integer.", status_code=503
        ) from exc
    if value < 1:
        raise ImageProviderError(
            "IMAGE_REQUEST_TIMEOUT_SECONDS must be greater than zero.", status_code=503
        )
    return value
