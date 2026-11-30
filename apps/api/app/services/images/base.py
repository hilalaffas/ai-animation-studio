from dataclasses import dataclass
from typing import Protocol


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
    async def generate(
        self,
        prompt: str,
        *,
        steps: int,
        seed: int | None,
    ) -> ImageGenerationResult: ...
