import os

from app.services.images.base import ImageProvider, ImageProviderError
from app.services.images.providers.cloudflare import CloudflareImageProvider
from app.services.images.providers.gemini import GeminiImageProvider
from app.services.images.providers.mock import MockImageProvider

PROVIDERS = {
    "cloudflare": CloudflareImageProvider,
    "gemini": GeminiImageProvider,
    "mock": MockImageProvider,  # offline tests: IMAGE_PROVIDER=mock
}


def default_provider_name() -> str:
    return os.getenv("IMAGE_PROVIDER", "cloudflare").strip().lower()


def get_image_provider(name: str | None = None) -> ImageProvider:
    """Return a provider by name; without a name use IMAGE_PROVIDER (default: cloudflare).

    An unknown name chosen by the API caller is a 422; an invalid IMAGE_PROVIDER is a 503.
    """
    requested = name is not None
    key = (name if requested else default_provider_name()).strip().lower()

    provider_class = PROVIDERS.get(key)
    if provider_class is None:
        raise ImageProviderError(
            f"Image provider '{key}' is not supported.",
            status_code=422 if requested else 503,
        )
    return provider_class()


def list_image_providers() -> list[dict]:
    default_name = default_provider_name()
    return [
        {"name": name, "is_default": name == default_name, **provider_class.info()}
        for name, provider_class in PROVIDERS.items()
    ]
