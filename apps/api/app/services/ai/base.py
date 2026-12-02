from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AIUsage:
    provider: str
    model: str
    duration_ms: int
    status: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class AIResult:
    text: str
    usage: AIUsage
    attempts: tuple[AIUsage, ...] = ()


class AIProviderError(RuntimeError):
    def __init__(
        self,
        message: str,
        attempts: tuple[AIUsage, ...] = (),
    ):
        super().__init__(message)
        self.attempts = attempts


class AIProvider(Protocol):
    async def generate(self, prompt: str) -> str:
        ...

    async def generate_with_usage(
        self, prompt: str, images: list[tuple[bytes, str]] | None = None
    ) -> AIResult:
        """``images``: optional (bytes, mime_type) pairs for vision-capable models."""
        ...
