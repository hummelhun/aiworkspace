"""Push notification delivery via ntfy."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar
import unicodedata
import requests

from pcx_monitor.monitor import PriceDrop
from pcx_monitor.scraper import Product

T = TypeVar("T")


def _ascii_header(value: str) -> str:
    """Normalize text for HTTP headers so latin-1 encoding never fails."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").strip()
    return ascii_text or "PCX Price Alert"


def _format_huf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " Ft"


def _stock_label(in_stock: bool) -> str:
    return "Készleten (Kosárba)" if in_stock else "Állapot ismeretlen"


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


def _send_batched_alerts(
    items: list[T],
    topic: str,
    *,
    base_url: str,
    max_individual: int,
    tags: str,
    build_individual: Callable[[T], tuple[str, str, str]],
    build_summary: Callable[[list[T]], tuple[str, str, str]],
) -> int:
    """Send individual notifications up to 5 items, or top items plus one summary."""
    if not items:
        return 0

    if len(items) <= 5:
        individual_items = items
        remaining_items: list[T] = []
    else:
        individual_items = items[:max_individual]
        remaining_items = items[max_individual:]

    sent = 0
    for item in individual_items:
        title, body, click_url = build_individual(item)
        send_ntfy_message(
            topic,
            title,
            body,
            base_url=base_url,
            click_url=click_url,
            tags=tags,
            priority="high",
        )
        sent += 1

    if remaining_items:
        title, body, click_url = build_summary(remaining_items)
        send_ntfy_message(
            topic,
            title,
            body,
            base_url=base_url,
            click_url=click_url,
            tags=tags,
        )
        sent += 1

    return sent


def notify_price_drops(
    drops: list[PriceDrop],
    topic: str,
    *,
    base_url: str = "https://ntfy.sh",
    max_individual: int = 3,
) -> int:
    """Send push notifications for detected price drops without flooding."""

    def _individual(drop: PriceDrop) -> tuple[str, str, str]:
        title = f"PCX areses: -{drop.drop_percent:.1f}%"
        body = (
            f"{drop.name}\n"
            f"Előző ár: {_format_huf(drop.previous_price)}\n"
            f"Új ár: {_format_huf(drop.current_price)} (-{drop.drop_percent:.1f}%)\n"
            f"Státusz: {_stock_label(drop.in_stock)}\n"
            f"{drop.url}"
        )
        return title, body, drop.url

    def _summary(rest: list[PriceDrop]) -> tuple[str, str, str]:
        lines = [f"További {len(rest)} termék ára csökkent legalább ennyivel:"]
        for drop in rest[:15]:
            lines.append(
                f"- {drop.name}: {_format_huf(drop.previous_price)} -> "
                f"{_format_huf(drop.current_price)} (-{drop.drop_percent:.1f}%)"
            )
        if len(rest) > 15:
            lines.append(f"... és még {len(rest) - 15} további termék.")
        return f"PCX: meg {len(rest)} akciós kartya", "\n".join(lines), rest[0].url

    return _send_batched_alerts(
        drops,
        topic,
        base_url=base_url,
        max_individual=max_individual,
        tags="chart_with_downwards_trend,computer",
        build_individual=_individual,
        build_summary=_summary,
    )


def notify_new_products(
    products: list[Product],
    topic: str,
    *,
    base_url: str = "https://ntfy.sh",
    max_individual: int = 3,
) -> int:
    """Send push notifications for newly added GPUs without flooding."""

    def _individual(product: Product) -> tuple[str, str, str]:
        title = "PCX uj videokartya"
        body = (
            f"{product.name}\n"
            f"Ár: {_format_huf(product.price)}\n"
            f"Státusz: {_stock_label(product.in_stock)}\n"
            f"{product.url}"
        )
        return title, body, product.url

    def _summary(rest: list[Product]) -> tuple[str, str, str]:
        lines = [f"További {len(rest)} új videókártya jelent meg a PCX kínálatában:"]
        for product in rest[:15]:
            lines.append(f"- {product.name}: {_format_huf(product.price)}")
        if len(rest) > 15:
            lines.append(f"... és még {len(rest) - 15} további termék.")
        return f"PCX: meg {len(rest)} uj videokartya", "\n".join(lines), rest[0].url

    return _send_batched_alerts(
        products,
        topic,
        base_url=base_url,
        max_individual=max_individual,
        tags="sparkles,computer",
        build_individual=_individual,
        build_summary=_summary,
    )
