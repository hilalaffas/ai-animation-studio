import os
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SpeechResult:
    audio_bytes: bytes
    content_type: str
    provider: str
    voice: str


class TTSProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class TTSProvider(Protocol):
    name: str

    def info(self) -> dict: ...

    async def synthesize(
        self, text: str, *, voice: str | None = None, length_scale: float = 1.0
    ) -> SpeechResult: ...


def read_tts_timeout(default: int = 120) -> int:
    raw = os.getenv("TTS_REQUEST_TIMEOUT_SECONDS", str(default))
    try:
        timeout = int(raw)
    except ValueError as exc:
        raise TTSProviderError(
            "TTS_REQUEST_TIMEOUT_SECONDS must be an integer.", status_code=503
        ) from exc
    if timeout < 1:
        raise TTSProviderError("TTS_REQUEST_TIMEOUT_SECONDS must be positive.", status_code=503)
    return timeout
