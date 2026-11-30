import asyncio
import base64
import binascii
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app.services.images.base import (
    ImageGenerationResult,
    ImageProviderError,
)


DEFAULT_MODEL = "@cf/black-forest-labs/flux-1-schnell"
MAX_IMAGE_BYTES = 20 * 1024 * 1024


class CloudflareImageProvider:
    name = "cloudflare"

    def __init__(self) -> None:
        self.account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        self.api_token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
        self.model = os.getenv("CLOUDFLARE_IMAGE_MODEL", DEFAULT_MODEL).strip()

    async def generate(
        self,
        prompt: str,
        *,
        steps: int,
        seed: int | None,
    ) -> ImageGenerationResult:
        if not self.account_id or not self.api_token:
            raise ImageProviderError(
                "Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN to enable image generation.",
                status_code=503,
            )
        return await asyncio.to_thread(self._generate_sync, prompt, steps, seed)

    def _generate_sync(
        self,
        prompt: str,
        steps: int,
        seed: int | None,
    ) -> ImageGenerationResult:
        model_path = quote(self.model, safe="@/-._")
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{quote(self.account_id, safe='')}/ai/run/{model_path}"
        )
        payload: dict[str, str | int] = {"prompt": prompt, "steps": steps}
        if seed is not None:
            payload["seed"] = seed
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
            with urlopen(request, timeout=120) as response:
                result = json.loads(response.read())
        except HTTPError as exc:
            status_code = 429 if exc.code == 429 else 502
            raise ImageProviderError(
                "Cloudflare Workers AI rejected the image request.",
                status_code=status_code,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ImageProviderError(
                "Cloudflare Workers AI is temporarily unavailable.",
                status_code=503,
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ImageProviderError(
                "Cloudflare Workers AI returned an invalid response.",
                status_code=502,
            ) from exc

        model_result = result.get("result") if isinstance(result, dict) else None
        image = model_result.get("image") if isinstance(model_result, dict) else None
        if not isinstance(image, str):
            raise ImageProviderError("Cloudflare response did not contain an image.")
        try:
            image_bytes = base64.b64decode(image, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ImageProviderError("Cloudflare returned invalid image data.") from exc
        if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
            raise ImageProviderError("Generated image is empty or exceeds 20 MB.", status_code=502)

        return ImageGenerationResult(
            image_bytes=image_bytes,
            content_type="image/jpeg",
            provider=self.name,
            model=self.model,
            seed=seed,
        )
