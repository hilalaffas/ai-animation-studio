import os
from app.services.ai.base import AIProvider
from app.services.ai.providers.gemini_provider import GeminiProvider
def get_ai_provider() -> AIProvider:
    provider_name = os.getenv(
        "AI_PROVIDER",
        "gemini",
    ).strip().lower()

    if provider_name == "gemini":
        return GeminiProvider()

    raise ValueError(
        f"AI provider '{provider_name}' belum didukung."
    )
