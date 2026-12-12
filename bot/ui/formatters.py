from html import escape

from bot.models import Provider, Title, TitleSummary, WatchOptions

CAPTION_LIMIT = 1024  # Telegram photo caption limit


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def summary_label(t: TitleSummary) -> str:
    icon = "🎬" if t.media_type == "movie" else "📺"
    year = f" ({t.year})" if t.year else ""
    return f"{icon} {t.title}{year}"


def title_card(t: Title) -> str:
    year = f" ({t.year})" if t.year else ""
    lines = [f"<b>{escape(t.title)}</b>{year}"]
    if t.tagline:
        lines.append(f"<i>{escape(t.tagline)}</i>")

    meta = [f"⭐ {t.rating}/10" if t.rating else None]
    if t.runtime:
        meta.append(f"⏱ {t.runtime // 60}h {t.runtime % 60}m" if t.runtime >= 60 else f"⏱ {t.runtime}m")
    if t.seasons:
        meta.append(f"📺 {t.seasons} season{'s' if t.seasons > 1 else ''}")
    meta_line = " · ".join(m for m in meta if m)
    if meta_line:
        lines.append(meta_line)
    if t.genres:
        lines.append("🎭 " + escape(", ".join(t.genres)))
    if t.cast:
        lines.append("👥 " + escape(", ".join(t.cast)))

    head = "\n".join(lines)
    room = CAPTION_LIMIT - len(head) - 2
    if t.overview and room > 50:
        head += "\n\n" + escape(_truncate(t.overview, room))
    return head


def _provider_line(p: Provider) -> str:
    return f"• {escape(p.name)}" + (" <i>(4K on some plans)</i>" if p.may_have_4k else "")


def watch_options(title: str, w: WatchOptions) -> str:
    out = [f"📺 <b>Where to watch “{escape(title)}”</b> — region {w.region}"]
    if w.is_empty:
        out.append("\nNot available on any tracked service in this region yet.")
        out.append("Try /region to switch country, or add it to your /watchlist.")
    else:
        for label, items in (
            ("▶️ Stream", w.stream),
            ("🆓 Free / with ads", w.free),
            ("💵 Rent", w.rent),
            ("🛒 Buy", w.buy),
        ):
            if items:
                out.append(f"\n<b>{label}</b>")
                out.extend(_provider_line(p) for p in items)
        if any(p.may_have_4k for p in w.stream + w.rent + w.buy):
            out.append("\n<i>4K is a hint based on the service, not confirmed for this title.</i>")
    out.append("\nAvailability data by JustWatch via TMDB.")
    return "\n".join(out)
