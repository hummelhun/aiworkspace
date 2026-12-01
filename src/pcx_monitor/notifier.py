"""Push notification delivery via ntfy."""

from __future__ import annotations

import unicodedata
import requests

from pcx_monitor.monitor import PriceDrop


def _ascii_header(value: str) -> str:
    """Normalize text for HTTP headers so latin-1 encoding never fails."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").strip()
    return ascii_text or "PCX Price Alert"


def _format_huf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " Ft"


def send_ntfy_message(
    topic: str,
    title: str,
    message: str,
    *,
    base_url: str = "https://ntfy.sh",
    click_url: str | None = None,
    tags: str = "chart_with_downwards_trend,computer",
    priority: str = "default",
    timeout: int = 15,
) -> None:
    """Send a single push notification to an ntfy topic."""
    clean_topic = topic.strip().strip("/")
    if not clean_topic:
        raise ValueError("ntfy topic must not be empty.")

    endpoint = f"{base_url.rstrip('/')}/{clean_topic}"
    headers = {
        "Title": _ascii_header(title),
        "Tags": tags,
        "Priority": priority,
        "Content-Type": "text/plain; charset=utf-8",
    }
    if click_url:
        headers["Click"] = click_url

    response = requests.post(
        endpoint,
        data=message.encode("utf-8"),
        headers=headers,
        timeout=timeout,
    )
    response.raise_for_status()


def notify_price_drops(
    drops: list[PriceDrop],
    topic: str,
    *,
    base_url: str = "https://ntfy.sh",
    max_individual: int = 3,
) -> int:
    """Send push notifications for detected price drops without flooding."""
    if not drops:
        return 0

    sent = 0
    if len(drops) <= 5:
        individual_drops = drops
        remaining_drops: list[PriceDrop] = []
    else:
        individual_drops = drops[:max_individual]
        remaining_drops = drops[max_individual:]

    for drop in individual_drops:
        stock_label = "Készleten (Kosárba)" if drop.in_stock else "Állapot ismeretlen"
        title = f"PCX areses: -{drop.drop_percent:.1f}%"
        body = (
            f"{drop.name}\n"
            f"Előző ár: {_format_huf(drop.previous_price)}\n"
            f"Új ár: {_format_huf(drop.current_price)} (-{drop.drop_percent:.1f}%)\n"
            f"Státusz: {stock_label}\n"
            f"{drop.url}"
        )
        send_ntfy_message(
            topic,
            title,
            body,
            base_url=base_url,
            click_url=drop.url,
            priority="high",
        )
        sent += 1

    if remaining_drops:
        lines = [f"További {len(remaining_drops)} termék ára csökkent legalább ennyivel:"]
        for drop in remaining_drops[:15]:
            lines.append(
                f"- {drop.name}: {_format_huf(drop.previous_price)} -> "
                f"{_format_huf(drop.current_price)} (-{drop.drop_percent:.1f}%)"
            )
        if len(remaining_drops) > 15:
            lines.append(f"... és még {len(remaining_drops) - 15} további termék.")
        send_ntfy_message(
            topic,
            f"PCX: meg {len(remaining_drops)} akciós kartya",
            "\n".join(lines),
            base_url=base_url,
            click_url=remaining_drops[0].url,
        )
        sent += 1

    return sent
