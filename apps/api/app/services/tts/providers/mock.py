"""Offline TTS (TTS_PROVIDER=mock): a quiet tone whose length follows the text length."""

import io
import math
import struct
import wave

from app.services.tts.base import SpeechResult


class MockTTSProvider:
    name = "mock"

    def info(self) -> dict:
        return {"name": "mock", "configured": True, "available": True, "default_voice": "mock-voice", "voices": ["mock-voice"]}

    async def synthesize(self, text: str, *, voice: str | None = None, length_scale: float = 1.0) -> SpeechResult:
        seconds = max(1.0, min(30.0, len(text) * 0.06 * length_scale))
        rate = 22050
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(b"".join(
                struct.pack("<h", int(2500 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(int(rate * seconds))
            ))
        return SpeechResult(audio_bytes=buffer.getvalue(), content_type="audio/wav", provider="mock", voice="mock-voice")
