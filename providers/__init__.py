"""Provider registry.

Provider *types* are registered here. Configure instances with either
  - PROVIDER=<type> + API_BASE_URL ...        (one provider), or
  - PROVIDERS=a,b + PROVIDER_A_BASE_URL ...   (several, aggregated by MultiProvider)
"""

from __future__ import annotations

from config import ConfigError, ProviderConfig, Settings
from providers.api_provider import ApiProvider
from providers.base import BaseProvider, ProviderError
from providers.multi import MultiProvider

PROVIDERS: dict[str, type[BaseProvider]] = {
    "api": ApiProvider,
}


def build_one(settings: Settings, config: ProviderConfig) -> BaseProvider:
    try:
        cls = PROVIDERS[config.type]
    except KeyError:
        known = ", ".join(sorted(PROVIDERS))
        raise ConfigError(
            f"Unknown provider type {config.type!r} for {config.name!r}; available: {known}"
        ) from None
    return cls(settings, config)


def get_provider(settings: Settings) -> BaseProvider:
    providers = [build_one(settings, cfg) for cfg in settings.provider_configs()]
    if len(providers) == 1:
        return providers[0]
    return MultiProvider(
        providers,
        timeout=settings.aggregate_timeout,
        breaker_threshold=settings.breaker_threshold,
        breaker_cooldown=settings.breaker_cooldown,
    )


__all__ = ["PROVIDERS", "BaseProvider", "ProviderError", "ApiProvider", "MultiProvider", "get_provider"]
