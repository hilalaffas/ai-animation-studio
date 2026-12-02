import asyncio
import base64
import binascii
import logging
import os
import re

from google import genai
from google.genai import errors, types

from app.services.images.base import (
    MAX_IMAGE_BYTES,
    ImageGenerationResult,
    ImageProviderError,
    detect_image_type,
    parse_model_list,
    read_timeout_seconds,
)

logger = logging.getLogger(__name__)

_MODEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class GeminiImageProvider:
    """Text-to-image through a Gemini image model (google-genai SDK).

    Needs GEMINI_API_KEY and GEMINI_IMAGE_MODEL (never guessed). Google's pricing page lists native
    image generation as unavailable on the free API tier, so this normally requires a billed
    project; without quota the API answers 429, surfaced here as 429.
    `steps` and `seed` are ignored by this provider.
    """

    name = "gemini"

    @classmethod
    def info(cls) -> dict:
        default_model = os.getenv("GEMINI_IMAGE_MODEL", "").strip()
        allowed = parse_model_list(os.getenv("GEMINI_IMAGE_MODELS", ""))
        if default_model and default_model not in allowed:
            allowed.insert(0, default_model)
        return {
            "configured": bool(os.getenv("GEMINI_API_KEY", "").strip() and default_model),
            "default_model": default_model or None,
            "models": allowed,
        }

    def __init__(self) -> None:
        self.api_key = os.getenv("GEMINI_API_KEY", "").strip()
        info = self.info()
        self.model = info["default_model"]
        self.allowed_models = tuple(info["models"])

    async def generate(
        self,
        prompt: str,
        *,
        steps: int,
        seed: int | None,
        model: str | None = None,
    ) -> ImageGenerationResult:
        if not self.api_key or not self.model:
            raise ImageProviderError(
                "Set GEMINI_API_KEY and GEMINI_IMAGE_MODEL to enable Gemini image generation.",
                status_code=503,
            )

        selected = model or self.model
        if selected not in self.allowed_models:
            raise ImageProviderError(
                "Model is not enabled for the gemini image provider.", status_code=422
            )
        if not _MODEL_PATTERN.match(selected):
            raise ImageProviderError("Configured Gemini image model id is invalid.", status_code=503)

        timeout = read_timeout_seconds()
        return await asyncio.to_thread(self._generate_sync, prompt, selected, timeout)

    def _generate_sync(self, prompt: str, model: str, timeout: int) -> ImageGenerationResult:
        try:
            client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=timeout * 1000),
            )
            response = client.interactions.create(
                model=model,
                input=prompt,
            )
        except errors.APIError as exc:
            self._raise_for_api_error(exc)
        except Exception as exc:
            logger.warning("Gemini image request failed | error_type=%s", type(exc).__name__)
            if "timeout" in type(exc).__name__.lower():
                raise ImageProviderError("Gemini image request timed out.", status_code=504) from exc
            raise ImageProviderError(
                "Gemini image generation is temporarily unavailable.", status_code=503
            ) from exc

        image_bytes = self._extract_image(response)
        content_type = detect_image_type(image_bytes)
        if content_type is None:
            raise ImageProviderError("Gemini returned an unsupported image format.")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise ImageProviderError("Generated image exceeds 20 MB.", status_code=502)

        return ImageGenerationResult(
            image_bytes=image_bytes,
            content_type=content_type,
            provider=self.name,
            model=model,
            seed=None,
        )

    @staticmethod
    def _raise_for_api_error(exc: errors.APIError) -> None:
        code = getattr(exc, "code", None)
        logger.warning("Gemini image request failed | http_status=%s", code)
        if code == 429:
            raise ImageProviderError(
                "Gemini image quota or rate limit reached (image generation may require a billed "
                "Gemini project).",
                status_code=429,
            ) from exc
        if code in (401, 403):
            raise ImageProviderError(
                "Gemini rejected the configured credentials.", status_code=502
            ) from exc
        if code in (400, 404, 422):
            raise ImageProviderError("Gemini rejected the image request or model.", status_code=422) from exc
        if code in (408, 504):
            raise ImageProviderError("Gemini image request timed out.", status_code=504) from exc
        raise ImageProviderError("Gemini image request failed.", status_code=502) from exc

    @staticmethod
    def _extract_image(response) -> bytes:
        output_image = getattr(response, "output_image", None)
        encoded = getattr(output_image, "data", None)
        if isinstance(encoded, str) and encoded:
            try:
                return base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ImageProviderError("Gemini returned invalid image data.") from exc

        # Keep compatibility with SDK response objects that expose output parts directly.
        for candidate in getattr(response, "candidates", None) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                data = getattr(inline, "data", None)
                mime = getattr(inline, "mime_type", None) or ""
                if isinstance(data, (bytes, bytearray)) and data and mime.startswith("image/"):
                    return bytes(data)

        feedback = getattr(response, "prompt_feedback", None)
        if getattr(feedback, "block_reason", None):
            raise ImageProviderError(
                "The prompt was blocked by Gemini's safety filters.", status_code=422
            )
        raise ImageProviderError("Gemini did not return an image.", status_code=502)
