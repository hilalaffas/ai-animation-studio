import asyncio
import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.services.tts.base import (
    SpeechResult,
    TTSProviderError,
    read_tts_timeout,
)

logger = logging.getLogger(__name__)
MAX_AUDIO_BYTES = 50 * 1024 * 1024


class PiperTTSProvider:
    name = "piper"

    def info(self) -> dict:
        base_url = os.getenv("PIPER_BASE_URL", "http://piper:5000").rstrip("/")
        default_voice = os.getenv("PIPER_DEFAULT_VOICE", "id_ID-news_tts-medium").strip()
        voices: list[str] = []
        available = False
        try:
            response = self._get_json(f"{base_url}/voices", timeout=2)
            voices = sorted(response.keys())
            available = bool(voices)
        except (OSError, ValueError, TTSProviderError):
            pass
        return {
            "name": self.name,
            "configured": bool(base_url and default_voice),
            "available": available,
            "default_voice": default_voice or None,
            "voices": voices,
        }

    async def synthesize(
        self, text: str, *, voice: str | None = None, length_scale: float = 1.0
    ) -> SpeechResult:
        timeout = read_tts_timeout()
        return await asyncio.to_thread(
            self._synthesize_sync,
            text,
            voice or os.getenv("PIPER_DEFAULT_VOICE", "id_ID-news_tts-medium").strip(),
            length_scale,
            timeout,
        )

    def _synthesize_sync(
        self, text: str, voice: str, length_scale: float, timeout: int
    ) -> SpeechResult:
        base_url = os.getenv("PIPER_BASE_URL", "http://piper:5000").rstrip("/")
        if not voice:
            raise TTSProviderError("Configure PIPER_DEFAULT_VOICE before synthesis.", status_code=503)

        try:
            voices = self._get_json(f"{base_url}/voices", timeout=min(timeout, 5))
        except TTSProviderError:
            raise
        except (OSError, ValueError) as exc:
            raise TTSProviderError("Piper TTS service is unavailable.", status_code=503) from exc
        if voice not in voices:
            raise TTSProviderError("Requested Piper voice is not installed.", status_code=422)

        payload = json.dumps({"text": text, "voice": voice, "length_scale": length_scale}).encode()
        request = Request(
            f"{base_url}/",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                audio_bytes = response.read(MAX_AUDIO_BYTES + 1)
                content_type = response.headers.get_content_type()
        except HTTPError as exc:
            logger.warning("Piper rejected synthesis | status=%s", exc.code)
            status = 422 if exc.code in {400, 404, 422} else 503
            raise TTSProviderError("Piper could not synthesize this text.", status_code=status) from exc
        except (TimeoutError, URLError) as exc:
            if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
                raise TTSProviderError("Piper TTS request timed out.", status_code=504) from exc
            raise TTSProviderError("Piper TTS service is unavailable.", status_code=503) from exc
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            raise TTSProviderError("Piper audio exceeded the 50 MiB limit.", status_code=502)
        if not audio_bytes.startswith(b"RIFF") or audio_bytes[8:12] != b"WAVE":
            raise TTSProviderError("Piper returned invalid WAV audio.", status_code=502)
        # Piper 1.4.2 returns WAV bytes with Flask's default text/html MIME type.
        if content_type not in {
            "audio/wav",
            "audio/x-wav",
            "application/octet-stream",
            "text/html",
        }:
            raise TTSProviderError("Piper returned an unsupported audio format.", status_code=502)
        return SpeechResult(
            audio_bytes=audio_bytes,
            content_type="audio/wav",
            provider=self.name,
            voice=voice,
        )

    @staticmethod
    def _get_json(url: str, *, timeout: int) -> dict:
        try:
            with urlopen(url, timeout=timeout) as response:
                return json.loads(response.read())
        except HTTPError as exc:
            raise TTSProviderError("Piper TTS service returned an error.", status_code=503) from exc
