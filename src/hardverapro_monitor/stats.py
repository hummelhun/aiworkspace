"""Daily unique-listing aggregation, JSON/CSV persistence, and Markdown report generation."""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime
import io
import json
from pathlib import Path
import statistics
from zoneinfo import ZoneInfo

from hardverapro_monitor.filters import FilterResult, model_sort_key

BUDAPEST_TZ = ZoneInfo("Europe/Budapest")

CSV_FIELDNAMES = [
    "date",
    "model",
    "count",
    "min_price",
    "max_price",
    "avg_price",
    "median_price",
    "min_title",
    "min_url",
    "max_title",
    "max_url",
]


def _format_huf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " Ft"


def _empty_state() -> dict:
    return {
        "current_date": None,
        "updated_at": None,
        "last_notified_date": None,
        "daily_listings": {},
        "last_run_excluded": {},
        "last_run_total_scraped": 0,
    }


def _empty_history() -> dict:
    return {
        "updated_at": None,
        "timezone": "Europe/Budapest",
        "days": {},
    }


def load_json_or_default(path: Path, default: dict) -> dict:
    """Load a JSON object from path or return a fresh default dict."""
    if not path.exists():
        return dict(default)
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return dict(default)
    data = json.loads(raw)
    if not isinstance(data, dict):
        return dict(default)
    return data


def save_json(path: Path, payload: dict) -> None:
    """Write JSON deterministically with UTF-8 encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(serialized, encoding="utf-8")


def compute_price_summary(entries: list[dict]) -> dict | None:
    """Compute min, max, average, and median statistics for a list of listing dicts."""
    if not entries:
        return None
    ordered = sorted(entries, key=lambda item: (int(item["price"]), str(item["title"])))
    prices = [int(item["price"]) for item in ordered]
    cheapest = ordered[0]
    priciest = ordered[-1]
    return {
        "count": len(prices),
        "min_price": cheapest["price"],
        "min_title": cheapest["title"],
        "min_url": cheapest["url"],
        "max_price": priciest["price"],
        "max_title": priciest["title"],
        "max_url": priciest["url"],
        "avg_price": round(statistics.fmean(prices)),
        "median_price": round(statistics.median(prices)),
    }


@dataclass(frozen=True)
class UpdateResult:
    """Result of updating daily state and historical statistics."""

    date_str: str
    changed: bool
    state: dict
    history: dict
    day_entry: dict


def update_daily_stats(
    filter_result: FilterResult,
    total_scraped: int,
    previous_state: dict,
    previous_history: dict,
    *,
    now: datetime | None = None,
) -> UpdateResult:
    """Merge valid listings into today's unique pool and update daily aggregated stats."""
    if total_scraped <= 0:
        raise ValueError("No listings scraped; aborting to preserve existing state.")

    current_dt = (now or datetime.now(BUDAPEST_TZ)).astimezone(BUDAPEST_TZ)
    date_str = current_dt.date().isoformat()
    timestamp = current_dt.isoformat(timespec="seconds")

    prev_date = previous_state.get("current_date")
    prev_daily = previous_state.get("daily_listings") if prev_date == date_str else {}
    if not isinstance(prev_daily, dict):
        prev_daily = {}
    daily_listings: dict[str, dict] = {k: dict(v) for k, v in prev_daily.items()}

    prev_excluded = previous_state.get("last_run_excluded")
    if not isinstance(prev_excluded, dict):
        prev_excluded = {}
    prev_total_scraped = int(previous_state.get("last_run_total_scraped") or 0)

    listings_changed = prev_date != date_str
    for item in filter_result.valid:
        listing_id = item.listing.listing_id
        existing = daily_listings.get(listing_id)
        if existing is None:
            daily_listings[listing_id] = {
                "title": item.listing.title,
                "model": item.model,
                "price": item.price,
                "url": item.listing.url,
                "first_seen_at": timestamp,
                "last_seen_at": timestamp,
            }
            listings_changed = True
        else:
            changed_fields = (
                existing.get("price") != item.price
                or existing.get("model") != item.model
                or existing.get("title") != item.listing.title
                or existing.get("url") != item.listing.url
            )
            if changed_fields:
                listings_changed = True
            existing.update(
                {
                    "title": item.listing.title,
                    "model": item.model,
                    "price": item.price,
                    "url": item.listing.url,
                    "last_seen_at": timestamp,
                }
            )

    metadata_changed = (
        filter_result.excluded_counts != prev_excluded
        or total_scraped != prev_total_scraped
    )
    changed = listings_changed or metadata_changed

    if not changed and date_str in previous_history.get("days", {}):
        existing_day = previous_history["days"][date_str]
        return UpdateResult(
            date_str=date_str,
            changed=False,
            state=dict(previous_state),
            history=dict(previous_history),
            day_entry=existing_day,
        )

    all_entries = list(daily_listings.values())
    grouped: dict[str, list[dict]] = defaultdict(list)
    for entry in all_entries:
        grouped[str(entry["model"])].append(entry)

    by_model: dict[str, dict] = {}
    for model in sorted(grouped, key=model_sort_key):
        summary = compute_price_summary(grouped[model])
        if summary is not None:
            by_model[model] = summary

    overall = compute_price_summary(all_entries)
    filtered_count = sum(filter_result.excluded_counts.values())

    day_entry = {
        "date": date_str,
        "updated_at": timestamp,
        "total_scraped_last_run": total_scraped,
        "valid_listings": len(all_entries),
        "filtered_count_last_run": filtered_count,
        "filtered_breakdown_last_run": dict(sorted(filter_result.excluded_counts.items())),
        "overall": overall,
        "by_model": by_model,
    }

    next_state = {
        "current_date": date_str,
        "updated_at": timestamp,
        "last_notified_date": previous_state.get("last_notified_date"),
        "daily_listings": daily_listings,
        "last_run_excluded": dict(sorted(filter_result.excluded_counts.items())),
        "last_run_total_scraped": total_scraped,
    }

    prev_days = previous_history.get("days")
    days = dict(prev_days) if isinstance(prev_days, dict) else {}
    days[date_str] = day_entry

    next_history = {
        "updated_at": timestamp,
        "timezone": "Europe/Budapest",
        "days": days,
    }

    return UpdateResult(
        date_str=date_str,
        changed=True,
        state=next_state,
        history=next_history,
        day_entry=day_entry,
    )


def render_csv(history: dict) -> str:
    """Serialize daily history into a flat CSV with ALL and per-model rows."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDNAMES)
    writer.writeheader()

    days = history.get("days", {})
    for date_str in sorted(days):
        day = days[date_str]
        overall = day.get("overall")
        if overall:
            writer.writerow({"date": date_str, "model": "ALL", **overall})
        by_model = day.get("by_model", {})
        for model in sorted(by_model, key=model_sort_key):
            writer.writerow({"date": date_str, "model": model, **by_model[model]})

    return buffer.getvalue()


def save_csv(path: Path, history: dict) -> None:
    """Write the daily statistics CSV to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_csv(history), encoding="utf-8", newline="")


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _md_link(title: str, url: str, max_len: int = 50) -> str:
    short = title if len(title) <= max_len else title[: max_len - 1].rstrip() + "…"
    return f"[{_escape_md_cell(short)}]({url})"


def render_markdown_report(history: dict, *, max_history_days: int = 30) -> str:
    """Render a readable Hungarian Markdown report from the daily statistics history."""
    days = history.get("days", {})
    updated_at = history.get("updated_at") or "—"
    lines = [
        "# HardverApró GeForce RTX 50xx – Napi árstatisztika",
        "",
        f"Utolsó frissítés (`Europe/Budapest`): **{updated_at}**",
        "",
        "Szűrési szabályok: jegelt (`jegelve`) hirdetések kizárva, csak numerikus `Ft` árak, "
        "kiegészítők/szolgáltatások/nem-50xx hirdetések kizárva, globális minimum ár + "
        "modellenkénti kiugróan alacsony ár (medián 60%-a alatt) kiszűrve.",
        "",
    ]

    if not days:
        lines.append("_Még nincs összegyűjtött napi adat._")
        return "\n".join(lines) + "\n"

    latest_date = max(days)
    latest = days[latest_date]
    lines.extend(
        [
            f"## Legfrissebb nap: {latest_date}",
            "",
            f"- Legutóbbi futáskor beolvasott hirdetések: **{latest.get('total_scraped_last_run', 0)}**",
            f"- Aznapi egyedi, szűrésen átment hirdetések: **{latest.get('valid_listings', 0)}**",
            f"- Legutóbbi futáskor kiszűrt hirdetések: **{latest.get('filtered_count_last_run', 0)}**",
        ]
    )

    breakdown = latest.get("filtered_breakdown_last_run") or {}
    if breakdown:
        parts = [f"`{reason}`: {count}" for reason, count in sorted(breakdown.items())]
        lines.append(f"- Kiszűrési okok: {', '.join(parts)}")

    lines.extend(
        [
            "",
            "### Modellenkénti bontás",
            "",
            "| Modell | Db | Min ár | Medián | Átlag | Max ár | Legolcsóbb | Legdrágább |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | :--- | :--- |",
        ]
    )

    by_model = latest.get("by_model", {})
    for model in sorted(by_model, key=model_sort_key):
        s = by_model[model]
        lines.append(
            f"| {model} | {s['count']} | {_format_huf(s['min_price'])} | "
            f"{_format_huf(s['median_price'])} | {_format_huf(s['avg_price'])} | "
            f"{_format_huf(s['max_price'])} | "
            f"{_md_link(s['min_title'], s['min_url'])} | "
            f"{_md_link(s['max_title'], s['max_url'])} |"
        )

    overall = latest.get("overall")
    if overall:
        lines.append(
            f"| **Összesen** | **{overall['count']}** | **{_format_huf(overall['min_price'])}** | "
            f"**{_format_huf(overall['median_price'])}** | **{_format_huf(overall['avg_price'])}** | "
            f"**{_format_huf(overall['max_price'])}** | "
            f"{_md_link(overall['min_title'], overall['min_url'])} | "
            f"{_md_link(overall['max_title'], overall['max_url'])} |"
        )

    recent_dates = sorted(days, reverse=True)[:max_history_days]
    lines.extend(
        [
            "",
            f"## Napi összesítő (utolsó {len(recent_dates)} nap)",
            "",
            "| Dátum | Db | Kiszűrt | Min ár | Medián | Átlag | Max ár |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for date_str in recent_dates:
        day = days[date_str]
        ov = day.get("overall")
        if not ov:
            continue
        lines.append(
            f"| {date_str} | {ov['count']} | {day.get('filtered_count_last_run', 0)} | "
            f"{_format_huf(ov['min_price'])} | {_format_huf(ov['median_price'])} | "
            f"{_format_huf(ov['avg_price'])} | {_format_huf(ov['max_price'])} |"
        )

    lines.extend(
        [
            "",
            "---",
            "Nyers adatok: `data/hardverapro_daily_stats.json` és `data/hardverapro_daily_stats.csv`.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_markdown_report(path: Path, history: dict) -> None:
    """Write the Markdown report file to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown_report(history), encoding="utf-8")


def load_state(path: Path) -> dict:
    """Load the daily HardverApró state JSON."""
    data = load_json_or_default(path, _empty_state())
    if not isinstance(data.get("daily_listings"), dict):
        return _empty_state()
    return data


def load_history(path: Path) -> dict:
    """Load the historical daily statistics JSON."""
    data = load_json_or_default(path, _empty_history())
    if not isinstance(data.get("days"), dict):
        return _empty_history()
    return data
