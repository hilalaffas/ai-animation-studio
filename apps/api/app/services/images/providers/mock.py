"""Offline image provider (IMAGE_PROVIDER=mock). Draws simple PNGs with the standard library."""

import hashlib
import struct
import zlib

from app.services.images.base import ImageGenerationResult


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def draw(prompt: str) -> bytes:
    digest = hashlib.sha256(prompt.encode()).digest()
    accent = (60 + digest[0] % 180, 30 + digest[1] % 80, 30 + digest[2] % 80)
    lowered = prompt.lower()
    is_character = lowered.startswith("single full-body character") or "reference sheet" in lowered
    w, h = (384, 512) if is_character else (768, 432)
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if is_character:  # flat white backdrop so the compositor's cutout can key it out
                head = (x - w // 2) ** 2 + (y - h // 4) ** 2 < (h // 8) ** 2
                body = w // 2 - w // 6 < x < w // 2 + w // 6 and h // 4 < y < h * 7 // 8
                row += bytes(accent) if (head or body) else b"\xff\xff\xff"
            else:  # night gradient + ground + moon
                moon = (x - w * 3 // 4) ** 2 + (y - h // 5) ** 2 < (h // 10) ** 2
                if moon:
                    row += b"\xee\xe6\xc0"
                elif y > h * 2 // 3:
                    row += bytes((15, 30 + digest[3] % 20, 20))
                else:
                    shade = 20 + y * 40 // h
                    row += bytes((shade, shade, 50 + y * 30 // h))
        rows.append(bytes(row))
    return _png(w, h, rows)


class MockImageProvider:
    name = "mock"

    @classmethod
    def info(cls) -> dict:
        return {"configured": True, "default_model": "mock-v1", "models": ["mock-v1"]}

    async def generate(self, prompt: str, *, steps: int, seed: int | None, model: str | None = None):
        return ImageGenerationResult(
            image_bytes=draw(prompt), content_type="image/png", provider="mock", model="mock-v1", seed=seed
        )
