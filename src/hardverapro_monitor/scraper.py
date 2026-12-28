"""Fetch and parse GeForce RTX 50xx listings from hardverapro.hu."""

from __future__ import annotations

from dataclasses import dataclass
import re
import time
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup
import requests

DEFAULT_CATEGORY_URL = (
    "https://hardverapro.hu/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html"
)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "hu-HU,hu;q=0.9,en;q=0.8",
}

_FT_PRICE_RE = re.compile(r"([\d\s\xa0]+)\s*Ft\b", re.IGNORECASE)
_MILLION_FT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*M\s*Ft\b", re.IGNORECASE)


@dataclass(frozen=True)
class Listing:
    """Represents a single scraped HardverApró classified ad."""

    listing_id: str
    title: str
    price: int | None
    price_text: str
    url: str
    is_iced: bool = False
    is_featured: bool = False


def parse_price_huf(price_text: str) -> int | None:
    """Extract an integer HUF price from HardverApró price text, or None for non-sales."""
    if not price_text:
        return None
    million_match = _MILLION_FT_RE.search(price_text)
    if million_match:
        value = round(float(million_match.group(1).replace(",", ".")) * 1_000_000)
        return value if value > 0 else None
    match = _FT_PRICE_RE.search(price_text)
    if not match:
        return None
    digits = re.sub(r"[^\d]", "", match.group(1))
    if not digits:
        return None
    value = int(digits)
    return value if value > 0 else None


def parse_hardverapro_listings(html: str, base_url: str = DEFAULT_CATEGORY_URL) -> list[Listing]:
    """Parse deduplicated HardverApró listings from a category HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    seen: dict[str, Listing] = {}

    for item in soup.select("li.media[data-uadid]"):
        listing_id = (item.get("data-uadid") or "").strip()
        if not listing_id:
            continue

        classes = {cls.strip() for cls in (item.get("class") or [])}
        title_link = item.select_one("div.uad-col-title h1 a[href]")
        if title_link is None:
            title_link = item.select_one("h1 a[href]")
        if title_link is None:
            continue

        title = title_link.get_text(" ", strip=True)
        if not title:
            continue
        url = urljoin(base_url, str(title_link["href"]).strip())

        # HardverApró shows exact HUF prices inside uad-col-title (even >= 1M Ft),
        # while uad-col-price abbreviates millions (e.g. "2,40M Ft").
        price_el = item.select_one("div.uad-col-title div.uad-price")
        col_price_el = item.select_one("div.uad-col-price div.uad-price")
        price_text = ""
        price: int | None = None
        for candidate in (price_el, col_price_el, item.select_one("div.uad-price")):
            if candidate is None:
                continue
            cand_text = candidate.get_text(" ", strip=True)
            cand_price = parse_price_huf(cand_text)
            if not price_text:
                price_text = cand_text
            if cand_price is not None:
                price_text = cand_text
                price = cand_price
                break
        iced_text = " ".join(
            el.get_text(" ", strip=True).lower()
            for el in (price_el, col_price_el)
            if el is not None
        )
        is_iced = ("uad-status-iced" in classes) or ("jegelve" in iced_text)
        is_featured = "featured" in classes

        seen[listing_id] = Listing(
            listing_id=listing_id,
            title=title,
            price=price,
            price_text=price_text,
            url=url,
            is_iced=is_iced,
            is_featured=is_featured,
        )

    return list(seen.values())


def extract_pagination_urls(html: str, base_url: str = DEFAULT_CATEGORY_URL) -> list[str]:
    """Discover additional category offset pages from pagination links in sorted order."""
    soup = BeautifulSoup(html, "html.parser")
    base_parsed = urlparse(base_url)
    offsets: dict[int, str] = {}

    for link in soup.select("a[href]"):
        href = str(link["href"]).strip()
        if "offset=" not in href:
            continue
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        if parsed.netloc != base_parsed.netloc or parsed.path != base_parsed.path:
            continue
        raw_offsets = parse_qs(parsed.query).get("offset")
        if not raw_offsets:
            continue
        try:
            offset_val = int(raw_offsets[0])
        except ValueError:
            continue
        if offset_val > 0 and offset_val not in offsets:
            offsets[offset_val] = full_url

    return [offsets[offset] for offset in sorted(offsets)]


def _fetch_with_session(
    session: requests.Session,
    url: str,
    *,
    timeout: int = 20,
    retries: int = 3,
) -> str:
    """Fetch a single URL using a shared session (required for HardverApró's _tc cookie)."""
    last_error: Exception | None = None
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


def scrape_hardverapro_category(
    url: str = DEFAULT_CATEGORY_URL,
    *,
    timeout: int = 20,
    retries: int = 3,
    max_pages: int = 20,
) -> list[Listing]:
    """Fetch all pages of a HardverApró category using one session and deduplicate ads."""
    session = requests.Session()
    first_html = _fetch_with_session(session, url, timeout=timeout, retries=retries)
    merged: dict[str, Listing] = {
        listing.listing_id: listing
        for listing in parse_hardverapro_listings(first_html, base_url=url)
    }

    extra_urls = extract_pagination_urls(first_html, base_url=url)[: max(0, max_pages - 1)]
    for page_url in extra_urls:
        page_html = _fetch_with_session(session, page_url, timeout=timeout, retries=retries)
        for listing in parse_hardverapro_listings(page_html, base_url=page_url):
            merged.setdefault(listing.listing_id, listing)

    return list(merged.values())
