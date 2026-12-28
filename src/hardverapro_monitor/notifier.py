"""Daily ntfy.sh summary notifications for HardverApró RTX 50xx statistics."""

from __future__ import annotations

from datetime import datetime

from hardverapro_monitor.filters import model_sort_key
from hardverapro_monitor.scraper import DEFAULT_CATEGORY_URL
from pcx_monitor.notifier import send_ntfy_message

DEFAULT_SUMMARY_HOUR = 20


def _format_huf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " Ft"


def should_send_daily_summary(
    state: dict,
    *,
    now_local: datetime,
    summary_hour: int = DEFAULT_SUMMARY_HOUR,
    force: bool = False,
) -> bool:
    """Return True if the daily summary has not yet been sent today and the hour is reached."""
    if force:
        return True
    if not (0 <= summary_hour <= 23):
        raise ValueError(f"summary_hour must be between 0 and 23, got {summary_hour}")
    today_str = now_local.date().isoformat()
    return now_local.hour >= summary_hour and state.get("last_notified_date") != today_str


def format_daily_summary(day_entry: dict) -> str:
    """Format a concise Hungarian summary body for ntfy push delivery."""
    date_str = day_entry.get("date", "")
    overall = day_entry.get("overall")
    if not overall:
        return f"HardverApró RTX 50xx ({date_str}): nem volt érvényes eladási hirdetés."

    lines = [
        f"Dátum: {date_str} ({overall['count']} db szűrt hirdetés, "
        f"{day_entry.get('filtered_count_last_run', 0)} kiszűrve)",
        f"Összesített min: {_format_huf(overall['min_price'])}",
        f"Összesített medián: {_format_huf(overall['median_price'])}",
        f"Összesített átlag: {_format_huf(overall['avg_price'])}",
        f"Összesített max: {_format_huf(overall['max_price'])}",
        "",
        "Modellenként (min | medián | max, db):",
    ]

    by_model = day_entry.get("by_model", {})
    for model in sorted(by_model, key=model_sort_key):
        s = by_model[model]
        lines.append(
            f"- {model}: {_format_huf(s['min_price'])} | "
            f"{_format_huf(s['median_price'])} | {_format_huf(s['max_price'])} ({s['count']} db)"
        )

    return "\n".join(lines)


def notify_daily_summary(
    day_entry: dict,
    topic: str,
    *,
    base_url: str = "https://ntfy.sh",
    click_url: str = DEFAULT_CATEGORY_URL,
) -> None:
    """Send the daily RTX 50xx market summary to the configured ntfy topic."""
    date_str = day_entry.get("date", "")
    title = f"HardverApro RTX 50xx napi osszesito ({date_str})"
    body = format_daily_summary(day_entry)
    send_ntfy_message(
        topic,
        title,
        body,
        base_url=base_url,
        click_url=click_url,
        tags="bar_chart,computer",
        priority="default",
    )
