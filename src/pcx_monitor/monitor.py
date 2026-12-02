"""Price-drop and new-product detection with persistent state handling."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path

from pcx_monitor.scraper import Product


@dataclass(frozen=True)
class PriceDrop:
    """Represents a detected price drop exceeding the configured threshold."""

    product_id: str
    name: str
    url: str
    previous_price: int
    current_price: int
    drop_percent: float
    in_stock: bool


@dataclass(frozen=True)
class MonitorResult:
    """Outcome of a single monitor run."""

    total_products: int
    new_products: int
    drops: list[PriceDrop]
    state: dict
    added_products: list[Product] = field(default_factory=list)
    baseline_initialized: bool = False


def load_state(path: Path) -> dict:
    """Load the persisted state JSON or return an empty baseline."""
    if not path.exists():
        return {"updated_at": None, "products": {}}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {"updated_at": None, "products": {}}
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("products"), dict):
        return {"updated_at": None, "products": {}}
    return data


def save_state(path: Path, state: dict) -> None:
    """Persist the updated state JSON deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(state, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(serialized, encoding="utf-8")


def evaluate_price_drops(
    products: list[Product],
    previous_state: dict,
    drop_percent: float = 10.0,
    now_iso: str | None = None,
) -> MonitorResult:
    """Compare current products against the previous run and build the next state."""
    if not (0 < drop_percent < 100):
        raise ValueError(f"drop_percent must be between 0 and 100, got {drop_percent}")
    if not products:
        raise ValueError("No products scraped; aborting to preserve existing state.")

    timestamp = now_iso or datetime.now(timezone.utc).isoformat(timespec="seconds")
    prev_products: dict = previous_state.get("products", {})
    had_baseline = bool(prev_products)
    next_products: dict = {k: dict(v) for k, v in prev_products.items()}

    drops: list[PriceDrop] = []
    added_products: list[Product] = []
    new_products = 0

    for product in products:
        prev_entry = prev_products.get(product.product_id)
        if isinstance(prev_entry, dict) and isinstance(prev_entry.get("price"), (int, float)):
            prev_price = int(prev_entry["price"])
            if prev_price > 0 and product.price < prev_price:
                pct = ((prev_price - product.price) / prev_price) * 100.0
                if pct >= drop_percent:
                    drops.append(
                        PriceDrop(
                            product_id=product.product_id,
                            name=product.name,
                            url=product.url,
                            previous_price=prev_price,
                            current_price=product.price,
                            drop_percent=round(pct, 2),
                            in_stock=product.in_stock,
                        )
                    )
        else:
            new_products += 1
            if had_baseline:
                added_products.append(product)

        next_products[product.product_id] = {
            "name": product.name,
            "price": product.price,
            "url": product.url,
            "in_stock": product.in_stock,
            "last_seen_at": timestamp,
        }

    drops.sort(key=lambda item: item.drop_percent, reverse=True)
    next_state = {
        "updated_at": timestamp,
        "products": next_products,
    }
    return MonitorResult(
        total_products=len(products),
        new_products=new_products,
        drops=drops,
        state=next_state,
        added_products=added_products,
        baseline_initialized=not had_baseline,
    )
