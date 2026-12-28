"""Model detection and outlier filtering for HardverApró RTX 50xx listings."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
import statistics
import unicodedata

from hardverapro_monitor.scraper import Listing

DEFAULT_MIN_PRICE_HUF = 100_000
DEFAULT_MIN_MEDIAN_RATIO = 0.60
DEFAULT_MIN_GROUP_FOR_OUTLIER = 5

MODEL_SORT_ORDER = (
    "RTX 5050",
    "RTX 5060",
    "RTX 5060 Ti 8GB",
    "RTX 5060 Ti 16GB",
    "RTX 5060 Ti",
    "RTX 5070",
    "RTX 5070 Ti",
    "RTX 5080",
    "RTX 5090",
)

_NON_SALE_RE = re.compile(
    r"\b("
    r"tamasz\w*|"
    r"kabel\w*|"
    r"adapter\w*|"
    r"wireview|"
    r"waterblock|"
    r"vizesblokk|"
    r"vizblokk|"
    r"backplate|"
    r"javitas\w*|"
    r"bga|"
    r"felvasarl\w*|"
    r"keresek|"
    r"keresem|"
    r"csak\s+doboz|"
    r"ures\s+doboz|"
    r"doboz\s+elado|"
    r"csak\s+huto|"
    r"huto\s+elado"
    r")\b"
)

_BASE_MODEL_RE = re.compile(r"(?<!\d)(5050|5060|5070|5080|5090)(?!\d)")
_SERIES_RE = re.compile(r"\b(5000\s*-?\s*es\s+szeria|rtx\s*50xx|geforce\s*50xx)\b")
_TI_AFTER_RE = {
    "5060": re.compile(r"(?<!\d)5060\s*-?\s*ti\b"),
    "5070": re.compile(r"(?<!\d)5070\s*-?\s*ti\b"),
}
_VRAM_16_RE = re.compile(r"(?<!\d)16\s*g(?:b)?\b")
_VRAM_8_RE = re.compile(r"(?<!\d)8\s*g(?:b)?\b")


def normalize_text(value: str) -> str:
    """Lowercase and strip accents for resilient Hungarian keyword matching."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return ascii_text.lower()


def is_accessory_or_non_sale(title: str) -> bool:
    """Return True when the title looks like an accessory, service, or buy request."""
    return bool(_NON_SALE_RE.search(normalize_text(title)))


def detect_rtx50_model(title: str) -> str | None:
    """Classify a listing title into a single RTX 50xx model name, or None if ambiguous."""
    folded = normalize_text(title)
    if _SERIES_RE.search(folded):
        return None

    base_models = list(dict.fromkeys(_BASE_MODEL_RE.findall(folded)))
    if len(base_models) != 1:
        return None

    base = base_models[0]
    if base in _TI_AFTER_RE and _TI_AFTER_RE[base].search(folded):
        if base == "5060":
            has_16 = bool(_VRAM_16_RE.search(folded))
            has_8 = bool(_VRAM_8_RE.search(folded))
            if has_16 and not has_8:
                return "RTX 5060 Ti 16GB"
            if has_8 and not has_16:
                return "RTX 5060 Ti 8GB"
            return "RTX 5060 Ti"
        return "RTX 5070 Ti"

    return f"RTX {base}"


@dataclass(frozen=True)
class FilteredListing:
    """A valid RTX 50xx GPU sale listing that passed all filters."""

    listing: Listing
    model: str
    price: int


@dataclass(frozen=True)
class FilterResult:
    """Filtered listings together with per-reason exclusion counts."""

    valid: list[FilteredListing]
    excluded_counts: dict[str, int]


def filter_listings(
    listings: list[Listing],
    *,
    min_price: int = DEFAULT_MIN_PRICE_HUF,
    min_median_ratio: float = DEFAULT_MIN_MEDIAN_RATIO,
    min_group_for_outlier: int = DEFAULT_MIN_GROUP_FOR_OUTLIER,
    exclude_iced: bool = True,
) -> FilterResult:
    """Filter out non-sales, iced ads, accessories, wrong models, and low price outliers."""
    if min_price < 0:
        raise ValueError(f"min_price must be >= 0, got {min_price}")
    if not (0 <= min_median_ratio < 1):
        raise ValueError(f"min_median_ratio must be in [0, 1), got {min_median_ratio}")

    excluded: dict[str, int] = {}

    def _exclude(reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1

    candidates: list[FilteredListing] = []
    for listing in listings:
        if listing.price is None or listing.price <= 0:
            _exclude("non_numeric_price")
            continue
        if exclude_iced and listing.is_iced:
            _exclude("iced")
            continue
        if is_accessory_or_non_sale(listing.title):
            _exclude("accessory_or_non_sale")
            continue
        model = detect_rtx50_model(listing.title)
        if model is None:
            _exclude("unknown_or_multi_model")
            continue
        if listing.price < min_price:
            _exclude("below_min_price")
            continue
        candidates.append(FilteredListing(listing=listing, model=model, price=listing.price))

    if min_median_ratio <= 0:
        return FilterResult(valid=candidates, excluded_counts=excluded)

    by_model: dict[str, list[int]] = defaultdict(list)
    for item in candidates:
        by_model[item.model].append(item.price)

    medians: dict[str, float] = {
        model: float(statistics.median(prices))
        for model, prices in by_model.items()
        if len(prices) >= min_group_for_outlier
    }

    valid: list[FilteredListing] = []
    for item in candidates:
        model_median = medians.get(item.model)
        if model_median is not None and item.price < model_median * min_median_ratio:
            _exclude("price_outlier_low")
            continue
        valid.append(item)

    return FilterResult(valid=valid, excluded_counts=excluded)


def model_sort_key(model: str) -> tuple[int, str]:
    """Return a deterministic ordering key for RTX 50xx model names."""
    try:
        return (MODEL_SORT_ORDER.index(model), model)
    except ValueError:
        return (len(MODEL_SORT_ORDER), model)
