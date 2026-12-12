"""Turns TMDB watch-provider data (sourced from JustWatch) into region-specific options."""

from bot.models import Provider, WatchOptions

# TMDB provider IDs for services that offer 4K/UHD on at least some plans.
# TMDB has no per-title resolution data, so this is only a hint.
PROVIDERS_WITH_4K = {
    8,     # Netflix
    9,     # Amazon Prime Video
    119,   # Amazon Prime Video (alt id)
    122,   # Disney+ Hotstar / JioHotstar
    337,   # Disney+
    350,   # Apple TV+
    2,     # Apple TV (store)
    3,     # Google Play Movies
    1899,  # Max
    15,    # Hulu
    531,   # Paramount+
}


def _providers(items: list[dict]) -> list[Provider]:
    items = sorted(items, key=lambda p: p.get("display_priority", 999))
    return [
        Provider(
            id=p["provider_id"],
            name=p["provider_name"],
            logo_path=p.get("logo_path"),
            may_have_4k=p["provider_id"] in PROVIDERS_WITH_4K,
        )
        for p in items
    ]


def build_watch_options(results: dict, region: str) -> WatchOptions:
    data = results.get(region.upper(), {})
    return WatchOptions(
        region=region.upper(),
        link=data.get("link"),
        stream=_providers(data.get("flatrate", [])),
        free=_providers(data.get("free", []) + data.get("ads", [])),
        rent=_providers(data.get("rent", [])),
        buy=_providers(data.get("buy", [])),
    )
