from app.services.tts.base import TTSProvider, TTSProviderError
import os

from app.services.tts.providers.mock import MockTTSProvider
from app.services.tts.providers.piper import PiperTTSProvider

PROVIDERS: dict[str, type[TTSProvider]] = {"piper": PiperTTSProvider, "mock": MockTTSProvider}


def get_tts_provider(name: str | None = None) -> TTSProvider:
    provider_name = (name or os.getenv("TTS_PROVIDER", "piper")).strip().lower()
    provider_class = PROVIDERS.get(provider_name)
    if provider_class is None:
        raise TTSProviderError(f"TTS provider '{provider_name}' is not supported.", status_code=422)
    return provider_class()


def list_tts_providers() -> list[dict]:
    return [provider_class().info() for provider_class in PROVIDERS.values()]
