import asyncio
import base64
import binascii
import json
import logging
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app.services.images.base import (
    MAX_IMAGE_BYTES,
    ImageGenerationResult,
    ImageProviderError,
    detect_image_type,
    parse_model_list,
    read_timeout_seconds,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "@cf/black-forest-labs/flux-1-schnell"

# 2-4 path segments; every segment starts with a letter/digit so ".." cannot appear.
_MODEL_PATTERN = re.compile(r"^@?[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*){1,3}$")


def _error_message(body: bytes) -> str | None:
    try:
        data = json.loads(body)
        errors = data.get("errors") if isinstance(data, dict) else None
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            message = errors[0].get("message")
            if isinstance(message, str) and message:
                return message[:200]
    except (ValueError, UnicodeDecodeError):
        pass
    return None


class CloudflareImageProvider:
    """Text-to-image through Cloudflare Workers AI (REST).

    The default model is CLOUDFLARE_IMAGE_MODEL (FLUX.1 schnell). Callers may request another
    model only if it is listed in CLOUDFLARE_IMAGE_MODELS (comma-separated allowlist). Models
    other than FLUX.1 schnell may use different request/response schemas or pricing.
    """

    name = "cloudflare"

    @classmethod
    def info(cls) -> dict:
        """Configuration state without raising or exposing secrets."""
        default_model = os.getenv("CLOUDFLARE_IMAGE_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
        allowed = parse_model_list(os.getenv("CLOUDFLARE_IMAGE_MODELS", ""))
        if default_model not in allowed:
            allowed.insert(0, default_model)
        return {
            "configured": bool(
                os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
                and os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
            ),
            "default_model": default_model,
            "models": allowed,
        }

    def __init__(self) -> None:
        self.account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        self.api_token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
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
        if not self.account_id or not self.api_token:
            raise ImageProviderError(
                "Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN to enable image generation.",
                status_code=503,
            )

        selected = model or self.model
        if selected not in self.allowed_models:
            raise ImageProviderError(
                "Model is not enabled for the cloudflare image provider.", status_code=422
            )
        if not _MODEL_PATTERN.match(selected):
            raise ImageProviderError(
                "Configured Cloudflare image model id is invalid.", status_code=503
            )

        timeout = read_timeout_seconds()
        return await asyncio.to_thread(self._generate_sync, prompt, steps, selected, timeout)

    def _generate_sync(
        self,
        prompt: str,
        steps: int,
        model: str,
        timeout: int,
    ) -> ImageGenerationResult:
        model_path = quote(model, safe="@/-._")
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{quote(self.account_id, safe='')}/ai/run/{model_path}"
        )
        # The Workers AI model page shows `seed` in examples, but the REST API
        # validator currently rejects it as an additional property (422).
        # Keep this adapter compatible with the live REST schema and don't
        # report an unapplied seed as generation metadata.
        payload: dict[str, str | int] = {"prompt": prompt, "steps": steps}
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=timeout) as response:
                response_type = response.headers.get_content_type()
                raw = response.read(MAX_IMAGE_BYTES * 2)
        except HTTPError as exc:
            self._raise_for_http_error(exc)
        except TimeoutError as exc:
            raise ImageProviderError("Cloudflare Workers AI timed out.", status_code=504) from exc
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ImageProviderError(
                    "Cloudflare Workers AI timed out.", status_code=504
                ) from exc
            raise ImageProviderError(
                "Cloudflare Workers AI is temporarily unavailable.", status_code=503
            ) from exc
        except OSError as exc:
            raise ImageProviderError(
                "Cloudflare Workers AI is temporarily unavailable.", status_code=503
            ) from exc

        image_bytes = self._extract_image(response_type, raw)
        content_type = detect_image_type(image_bytes)
        if content_type is None:
            raise ImageProviderError("Cloudflare returned an unsupported image format.")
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
    def _raise_for_http_error(exc: HTTPError) -> None:
        try:
            body = exc.read(65536)
        except OSError:
            body = b""
        logger.warning("Cloudflare image request failed | http_status=%s", exc.code)

        if exc.code == 429:
            raise ImageProviderError(
                "Cloudflare rate limit or daily free allocation reached.", status_code=429
            ) from exc
        if exc.code in (401, 403):
            raise ImageProviderError(
                "Cloudflare rejected the configured credentials.", status_code=502
            ) from exc
        if exc.code in (400, 422):
            detail = "Cloudflare Workers AI rejected the image request."
            provider_message = _error_message(body)
            if provider_message:
                detail = f"{detail} {provider_message}"
            raise ImageProviderError(detail, status_code=422) from exc
        if exc.code in (408, 504):
            raise ImageProviderError("Cloudflare Workers AI timed out.", status_code=504) from exc
        raise ImageProviderError(
            "Cloudflare Workers AI rejected the image request.", status_code=502
        ) from exc

    @staticmethod
    def _extract_image(response_type: str, raw: bytes) -> bytes:
        if response_type.startswith("image/"):
            return raw

        try:
            body = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ImageProviderError(
                "Cloudflare Workers AI returned an invalid response.", status_code=502
            ) from exc

        if not isinstance(body, dict) or body.get("success") is False:
            raise ImageProviderError("Cloudflare Workers AI reported a failure.")
        result = body.get("result", body)
        image = result.get("image") if isinstance(result, dict) else None
        if not isinstance(image, str) or not image:
            raise ImageProviderError("Cloudflare response did not contain an image.")
        try:
            return base64.b64decode(image)
        except (binascii.Error, ValueError) as exc:
            raise ImageProviderError("Cloudflare returned invalid image data.") from exc
