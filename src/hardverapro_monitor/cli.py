"""Command-line interface for the HardverApró GeForce RTX 50xx daily price monitor."""

from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path

from hardverapro_monitor.filters import (
    DEFAULT_MIN_MEDIAN_RATIO,
    DEFAULT_MIN_PRICE_HUF,
    filter_listings,
    model_sort_key,
)
from hardverapro_monitor.notifier import (
    DEFAULT_SUMMARY_HOUR,
    format_daily_summary,
    notify_daily_summary,
    should_send_daily_summary,
)
from hardverapro_monitor.scraper import DEFAULT_CATEGORY_URL, scrape_hardverapro_category
from hardverapro_monitor.stats import (
    BUDAPEST_TZ,
    load_history,
    load_state,
    save_csv,
    save_json,
    save_markdown_report,
    update_daily_stats,
)
from pcx_monitor.notifier import send_ntfy_message

DEFAULT_STATE_FILE = "data/hardverapro_state.json"
DEFAULT_HISTORY_FILE = "data/hardverapro_daily_stats.json"
DEFAULT_CSV_FILE = "data/hardverapro_daily_stats.csv"
DEFAULT_REPORT_FILE = "docs/hardverapro_report.md"
DEFAULT_NTFY_BASE_URL = "https://ntfy.sh"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Track daily GeForce RTX 50xx price statistics on hardverapro.hu."
    )
    parser.add_argument(
        "--url",
        default=os.getenv("HARDVERAPRO_URL", DEFAULT_CATEGORY_URL),
        help="HardverApró category URL to scrape.",
    )
    parser.add_argument(
        "--state-file",
        default=os.getenv("HARDVERAPRO_STATE_FILE", DEFAULT_STATE_FILE),
        help=f"Daily working state JSON path (default: {DEFAULT_STATE_FILE}).",
    )
    parser.add_argument(
        "--history-file",
        default=os.getenv("HARDVERAPRO_HISTORY_FILE", DEFAULT_HISTORY_FILE),
        help=f"Daily aggregated history JSON path (default: {DEFAULT_HISTORY_FILE}).",
    )
    parser.add_argument(
        "--csv-file",
        default=os.getenv("HARDVERAPRO_CSV_FILE", DEFAULT_CSV_FILE),
        help=f"Daily aggregated history CSV path (default: {DEFAULT_CSV_FILE}).",
    )
    parser.add_argument(
        "--report-file",
        default=os.getenv("HARDVERAPRO_REPORT_FILE", DEFAULT_REPORT_FILE),
        help=f"Auto-generated Markdown report path (default: {DEFAULT_REPORT_FILE}).",
    )
    parser.add_argument(
        "--min-price",
        type=int,
        default=int(os.getenv("HARDVERAPRO_MIN_PRICE_HUF", str(DEFAULT_MIN_PRICE_HUF))),
        help=f"Absolute minimum valid price in HUF (default: {DEFAULT_MIN_PRICE_HUF}).",
    )
    parser.add_argument(
        "--min-median-ratio",
        type=float,
        default=float(os.getenv("HARDVERAPRO_MIN_MEDIAN_RATIO", str(DEFAULT_MIN_MEDIAN_RATIO))),
        help=(
            "Per-model minimum price as a fraction of the model median "
            f"(default: {DEFAULT_MIN_MEDIAN_RATIO})."
        ),
    )
    parser.add_argument(
        "--include-iced",
        action="store_true",
        help="Include iced ('jegelve') listings in statistics (excluded by default).",
    )
    parser.add_argument(
        "--summary-hour",
        type=int,
        default=int(os.getenv("HARDVERAPRO_SUMMARY_HOUR", str(DEFAULT_SUMMARY_HOUR))),
        help=f"Local hour (Europe/Budapest) to send the once-daily ntfy summary (default: {DEFAULT_SUMMARY_HOUR}).",
    )
    parser.add_argument(
        "--ntfy-topic",
        default=os.getenv("NTFY_HARDVERAPRO_TOPIC", ""),
        help="ntfy topic name for the daily summary (or set NTFY_HARDVERAPRO_TOPIC).",
    )
    parser.add_argument(
        "--ntfy-base-url",
        default=os.getenv("NTFY_BASE_URL", DEFAULT_NTFY_BASE_URL),
        help=f"ntfy server base URL (default: {DEFAULT_NTFY_BASE_URL}).",
    )
    parser.add_argument(
        "--send-summary-now",
        action="store_true",
        help="Force sending the daily ntfy summary regardless of hour or previous notification.",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Skip sending ntfy notifications while still updating stats/reports.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scrape, filter, and print statistics without saving files or sending notifications.",
    )
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="Send a single test notification to the configured ntfy topic and exit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.test_notify:
        if not args.ntfy_topic:
            raise SystemExit(
                "NTFY_HARDVERAPRO_TOPIC / --ntfy-topic is required for --test-notify."
            )
        send_ntfy_message(
            args.ntfy_topic,
            "HardverApro RTX 50xx Monitor Test",
            "Teszt push értesítés a HardverApró RTX 50xx árstatisztika figyelőből.",
            base_url=args.ntfy_base_url,
            tags="white_check_mark,bar_chart",
        )
        print("Test notification sent successfully.")
        return 0

    state_path = Path(args.state_file)
    history_path = Path(args.history_file)
    csv_path = Path(args.csv_file)
    report_path = Path(args.report_file)

    now_local = datetime.now(BUDAPEST_TZ)
    previous_state = load_state(state_path)
    previous_history = load_history(history_path)

    listings = scrape_hardverapro_category(args.url)
    filter_result = filter_listings(
        listings,
        min_price=args.min_price,
        min_median_ratio=args.min_median_ratio,
        exclude_iced=not args.include_iced,
    )
    result = update_daily_stats(
        filter_result,
        total_scraped=len(listings),
        previous_state=previous_state,
        previous_history=previous_history,
        now=now_local,
    )

    print(
        f"Scraped {len(listings)} listings; valid today (unique): "
        f"{result.day_entry['valid_listings']}; excluded last run: "
        f"{result.day_entry['filtered_count_last_run']} "
        f"({result.day_entry['filtered_breakdown_last_run']})."
    )
    print(format_daily_summary(result.day_entry))

    if args.dry_run:
        print("Dry run enabled: files and notifications were skipped.")
        return 0

    outputs_missing = not all(
        path.exists() for path in (state_path, history_path, csv_path, report_path)
    )
    state_to_save = dict(result.state)
    state_dirty = result.changed or outputs_missing

    if result.changed or outputs_missing:
        save_json(history_path, result.history)
        save_csv(csv_path, result.history)
        save_markdown_report(report_path, result.history)
        print(
            f"Updated {history_path}, {csv_path}, and {report_path} "
            f"(models: {', '.join(sorted(result.day_entry.get('by_model', {}), key=model_sort_key))})."
        )
    else:
        print("No listing or statistics changes since the previous run; skipped report rewrite.")

    if not args.no_notify and should_send_daily_summary(
        state_to_save,
        now_local=now_local,
        summary_hour=args.summary_hour,
        force=args.send_summary_now,
    ):
        if not args.ntfy_topic:
            print(
                "Warning: daily summary is due, but NTFY_HARDVERAPRO_TOPIC is empty; "
                "skipping notification."
            )
        else:
            notify_daily_summary(
                result.day_entry,
                args.ntfy_topic,
                base_url=args.ntfy_base_url,
                click_url=args.url,
            )
            state_to_save["last_notified_date"] = result.date_str
            state_dirty = True
            print(f"Sent daily summary notification for {result.date_str}.")

    if state_dirty:
        save_json(state_path, state_to_save)
        print(f"Saved state to {state_path}.")

    return 0
