import os

from app.services.images.base import ImageProvider
from app.services.images.providers.cloudflare import CloudflareImageProvider


def get_image_provider() -> ImageProvider:
    provider_name = os.getenv("IMAGE_PROVIDER", "cloudflare").strip().lower()
    if provider_name == "cloudflare":
        return CloudflareImageProvider()
    raise ValueError(f"Image provider '{provider_name}' is not supported.")
