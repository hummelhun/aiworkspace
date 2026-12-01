"""Fetch and parse product listings from pcx.hu."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import requests

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "hu-HU,hu;q=0.9,en;q=0.8",
}


@dataclass(frozen=True)
class Product:
    """Represents a scraped product entry."""

    product_id: str
    name: str
    price: int
    url: str
    in_stock: bool


def fetch_html(url: str, timeout: int = 20, retries: int = 3) -> str:
    """Fetch HTML from a URL with retries for transient failures."""
    last_error: Exception | None = None
    session = requests.Session()
    for attempt in range(1, retries + 1):
        try:
            response = session.get(url, headers=DEFAULT_HEADERS, timeout=timeout)
            if response.status_code >= 500:
                raise RuntimeError(f"Server error HTTP {response.status_code} for {url}")
            if response.status_code != 200:
                raise RuntimeError(f"Unexpected HTTP {response.status_code} for {url}")
            response.encoding = response.apparent_encoding or "utf-8"
            return response.text
        except (requests.RequestException, RuntimeError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_error}")


def _parse_price(raw_value: object) -> int | None:
    """Convert raw numeric or formatted HUF price text into an integer."""
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float)):
        parsed = round(float(raw_value))
        return parsed if parsed > 0 else None

    text = str(raw_value).strip().replace("\xa0", "").replace(" ", "")
    if not text:
        return None
    try:
        parsed = round(float(text.replace(",", ".")))
        return parsed if parsed > 0 else None
    except ValueError:
        digits = re.sub(r"[^\d]", "", text)
        if not digits:
            return None
        parsed = int(digits)
        return parsed if parsed > 0 else None


def _parse_depot_product(card) -> dict:
    """Extract product metadata from the card's data-statistic-depot JSON."""
    raw_depot = card.get("data-statistic-depot")
    if not raw_depot:
        return {}
    try:
        payload = json.loads(raw_depot)
    except (TypeError, json.JSONDecodeError):
        return {}
    products = payload.get("data", {}).get("products", {})
    return products if isinstance(products, dict) else {}


def parse_pcx_products(html: str, base_url: str = "https://www.pcx.hu") -> list[Product]:
    """Parse deduplicated product cards from a PCX category HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    seen_ids: dict[str, Product] = {}

    for card in soup.select("div.obox[data-prod-iden]"):
        product_id = (card.get("data-prod-iden") or "").strip()
        if not product_id:
            continue

        depot = _parse_depot_product(card)
        name_el = card.select_one("a.prod-name")
        meta_name = card.select_one("meta[itemprop='name']")

        name = ""
        if name_el is not None:
            name = name_el.get_text(" ", strip=True)
        if not name and meta_name is not None:
            name = (meta_name.get("content") or "").strip()
        if not name:
            name = str(depot.get("name") or "").strip()
        if not name:
            continue

        href = ""
        if name_el is not None and name_el.get("href"):
            href = str(name_el["href"]).strip()
        else:
            img_link = card.select_one(".prod-imgc a[href]")
            if img_link is not None:
                href = str(img_link["href"]).strip()
        url = urljoin(base_url, href) if href else base_url

        price: int | None = None
        real_price_meta = card.select_one("div.real-price meta[itemprop='price']")
        if real_price_meta is not None:
            price = _parse_price(real_price_meta.get("content"))
        if price is None:
            any_price_meta = card.select_one("meta[itemprop='price']")
            if any_price_meta is not None:
                price = _parse_price(any_price_meta.get("content"))
        if price is None:
            price = _parse_price(depot.get("price"))
        if price is None:
            amount_el = card.select_one("div.real-price .amount")
            if amount_el is not None:
                price = _parse_price(amount_el.get_text(" ", strip=True))
        if price is None:
            continue

        in_stock = bool(card.select_one("button.basket-insert")) or (
            "kosárba" in card.get_text(" ", strip=True).lower()
        )

        seen_ids[product_id] = Product(
            product_id=product_id,
            name=name,
            price=price,
            url=url,
            in_stock=in_stock,
        )

    return list(seen_ids.values())


def scrape_categories(urls: list[str]) -> list[Product]:
    """Fetch and merge products across one or more PCX category URLs."""
    merged: dict[str, Product] = {}
    for url in urls:
        html = fetch_html(url)
        for product in parse_pcx_products(html, base_url=url):
            merged[product.product_id] = product
    return list(merged.values())
