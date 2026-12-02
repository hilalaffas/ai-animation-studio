from app.services.ai.base import AIResult
from app.services.gemini import (
    generate_response,
    generate_response_with_usage,
)


class GeminiProvider:
    async def generate(self, prompt: str) -> str:
        return await generate_response(prompt)

    async def generate_with_usage(
        self, prompt: str, images: list[tuple[bytes, str]] | None = None
    ) -> AIResult:
        return await generate_response_with_usage(prompt, images)
