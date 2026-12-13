"""Provider registry.

Register new providers here; select one at runtime with PROVIDER=<name>.
"""

from __future__ import annotations

from config import ConfigError, Settings
from providers.api_provider import ApiProvider
from providers.base import BaseProvider, ProviderError

PROVIDERS: dict[str, type[BaseProvider]] = {
    "api": ApiProvider,
}


def get_provider(settings: Settings) -> BaseProvider:
    try:
        cls = PROVIDERS[settings.provider]
    except KeyError:
        known = ", ".join(sorted(PROVIDERS))
        raise ConfigError(f"Unknown PROVIDER {settings.provider!r}; available: {known}") from None
    return cls(settings)


__all__ = ["PROVIDERS", "BaseProvider", "ProviderError", "ApiProvider", "get_provider"]
