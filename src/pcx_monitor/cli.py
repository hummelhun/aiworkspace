"""Command-line interface for the PCX price-drop and new-GPU monitors."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from pcx_monitor.monitor import evaluate_price_drops, load_state, save_state
from pcx_monitor.notifier import (
    notify_new_products,
    notify_price_drops,
    send_ntfy_message,
)
from pcx_monitor.scraper import scrape_categories

DEFAULT_CATEGORY_URL = "https://www.pcx.hu/videokartya"
DEFAULT_STATE_FILE = "data/state.json"
DEFAULT_NEW_GPU_STATE_FILE = "data/new_gpu_state.json"
DEFAULT_NTFY_BASE_URL = "https://ntfy.sh"


def _parse_urls(raw: str) -> list[str]:
    urls = [part.strip() for part in raw.split(",") if part.strip()]
    if not urls:
        raise ValueError("At least one category URL must be provided.")
    return urls


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Monitor pcx.hu GPU listings for price drops or newly added products."
    )
    parser.add_argument(
        "--mode",
        choices=["price-drop", "new-gpu", "both"],
        default=os.getenv("MONITOR_MODE", "price-drop"),
        help="Monitor mode: price-drop (default), new-gpu, or both.",
    )
    parser.add_argument(
        "--drop-percent",
        type=float,
        default=float(os.getenv("DROP_PERCENT", "10.0")),
        help="Minimum percentage drop vs. previous run to alert (default: 10.0).",
    )
    parser.add_argument(
        "--urls",
        default=os.getenv("CATEGORY_URLS", DEFAULT_CATEGORY_URL),
        help="Comma-separated PCX category URLs to monitor.",
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help="Path to the JSON state file (defaults to data/state.json or data/new_gpu_state.json).",
    )
    parser.add_argument(
        "--ntfy-topic",
        default=os.getenv("NTFY_TOPIC", ""),
        help="ntfy topic name (or set NTFY_TOPIC env var).",
    )
    parser.add_argument(
        "--new-gpu-ntfy-topic",
        default=os.getenv("NTFY_NEW_GPU_TOPIC", ""),
        help="ntfy topic for new-GPU alerts in 'both' or 'new-gpu' mode.",
    )
    parser.add_argument(
        "--ntfy-base-url",
        default=os.getenv("NTFY_BASE_URL", DEFAULT_NTFY_BASE_URL),
        help="ntfy server base URL (default: https://ntfy.sh).",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Skip sending ntfy notifications while still updating state.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scrape and compare without saving state or sending notifications.",
    )
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="Send a single test notification to the configured ntfy topic and exit.",
    )
    return parser


def _resolve_state_path(args: argparse.Namespace) -> Path:
    if args.state_file:
        return Path(args.state_file)
    env_state = os.getenv("STATE_FILE")
    if env_state:
        return Path(env_state)
    if args.mode == "new-gpu":
        return Path(DEFAULT_NEW_GPU_STATE_FILE)
    return Path(DEFAULT_STATE_FILE)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    new_gpu_topic = args.new_gpu_ntfy_topic or args.ntfy_topic

    if args.test_notify:
        topic = new_gpu_topic if args.mode == "new-gpu" else args.ntfy_topic
        if not topic:
            raise SystemExit("NTFY_TOPIC / --ntfy-topic is required for --test-notify.")
        send_ntfy_message(
            topic,
            "PCX Monitor Test",
            f"Teszt push értesítés a PCX videókártya figyelőből ({args.mode}).",
            base_url=args.ntfy_base_url,
            tags="white_check_mark,computer",
        )
        print("Test notification sent successfully.")
        return 0

    urls = _parse_urls(args.urls)
    state_path = _resolve_state_path(args)
    previous_state = load_state(state_path)
    products = scrape_categories(urls)
    result = evaluate_price_drops(products, previous_state, drop_percent=args.drop_percent)

    if args.mode == "new-gpu":
        if result.baseline_initialized:
            print(
                f"Initialized baseline with {result.total_products} products "
                f"(0 new-GPU alerts on initial run)."
            )
        else:
            print(
                f"Scanned {result.total_products} products "
                f"({len(result.added_products)} newly added)."
            )
    else:
        print(
            f"Scanned {result.total_products} products "
            f"({result.new_products} new, {len(result.drops)} drops >= {args.drop_percent:.1f}%)."
        )

    if args.mode in ("price-drop", "both"):
        for drop in result.drops:
            print(
                f"DROP -{drop.drop_percent:.1f}%: {drop.name} "
                f"({drop.previous_price} Ft -> {drop.current_price} Ft) {drop.url}"
            )

    if args.mode in ("new-gpu", "both"):
        for product in result.added_products:
            print(f"NEW GPU: {product.name} ({product.price} Ft) {product.url}")

    if not args.dry_run:
        if not args.no_notify:
            if args.mode in ("price-drop", "both") and result.drops:
                if not args.ntfy_topic:
                    print("Warning: drops detected but NTFY_TOPIC is empty; skipping notifications.")
                else:
                    sent = notify_price_drops(
                        result.drops,
                        args.ntfy_topic,
                        base_url=args.ntfy_base_url,
                    )
                    print(f"Sent {sent} price-drop ntfy notification(s).")

            if args.mode in ("new-gpu", "both") and result.added_products:
                if not new_gpu_topic:
                    print(
                        "Warning: new GPUs detected but NTFY_NEW_GPU_TOPIC / NTFY_TOPIC is empty; "
                        "skipping notifications."
                    )
                else:
                    sent = notify_new_products(
                        result.added_products,
                        new_gpu_topic,
                        base_url=args.ntfy_base_url,
                    )
                    print(f"Sent {sent} new-GPU ntfy notification(s).")

        save_state(state_path, result.state)
        print(f"Saved state to {state_path}.")
    else:
        print("Dry run enabled: state and notifications were skipped.")

    return 0
