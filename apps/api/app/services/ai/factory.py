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

    if provider_name == "mock":  # offline plumbing tests, no quota
        from app.services.ai.providers.mock_provider import MockProvider

        return MockProvider()

    raise ValueError(
        f"AI provider '{provider_name}' belum didukung."
    )
