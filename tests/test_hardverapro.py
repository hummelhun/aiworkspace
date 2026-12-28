"""Unit tests for the HardverApró RTX 50xx daily price monitor."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hardverapro_monitor.cli import main as cli_main
from hardverapro_monitor.filters import detect_rtx50_model, filter_listings
from hardverapro_monitor.notifier import format_daily_summary, should_send_daily_summary
from hardverapro_monitor.scraper import (
    DEFAULT_CATEGORY_URL,
    Listing,
    extract_pagination_urls,
    parse_hardverapro_listings,
    parse_price_huf,
)
from hardverapro_monitor.stats import (
    BUDAPEST_TZ,
    load_history,
    load_state,
    render_csv,
    render_markdown_report,
    update_daily_stats,
)

SAMPLE_HTML = """
<html>
<body>
  <ul>
    <li class="media" data-uadid="1001">
      <div class="uad-col uad-col-title">
        <h1>
          <a href="/apro/rtx_5080_test/friss.html">Gainward GeForce RTX 5080 Phantom GS 16GB</a>
          <small class="uad-time">– ma 12:00</small>
        </h1>
        <div class="uad-price"><span class="text-nowrap">749 990 Ft</span></div>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price"><span class="text-nowrap">749 990 Ft</span></div>
      </div>
    </li>
    <!-- Duplicate listing ID should be deduplicated -->
    <li class="media featured" data-uadid="1001">
      <div class="uad-col uad-col-title">
        <h1><a href="/apro/rtx_5080_test/friss.html">Gainward GeForce RTX 5080 Phantom GS 16GB</a></h1>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price">749 990 Ft</div>
      </div>
    </li>
    <li class="media uad-status-iced" data-uadid="1002">
      <div class="uad-col uad-col-title">
        <h1><a href="/apro/rtx_5070_iced/friss.html">MSI Gaming Trio RTX 5070 12GB</a></h1>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price">320 000 Ft jegelve</div>
      </div>
    </li>
    <li class="media" data-uadid="1003">
      <div class="uad-col uad-col-title">
        <h1><a href="/apro/wtb/friss.html">KERESEK RTX 5070 videókártyát</a></h1>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price">Keresem</div>
      </div>
    </li>
    <li class="media" data-uadid="1004">
      <div class="uad-col uad-col-title">
        <h1><a href="/apro/support/friss.html">Új - VGA támasztékok RTX 5090</a></h1>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price"><span class="text-nowrap">1 699 Ft</span></div>
      </div>
    </li>
    <li class="media" data-uadid="1005">
      <div class="uad-col uad-col-title">
        <h1><a href="/apro/rtx_5090_exact/friss.html">ASUS RTX 5090 ASTRAL 32GB</a></h1>
        <div class="uad-price"><span class="text-nowrap">2 399 990 Ft</span></div>
      </div>
      <div class="uad-col uad-col-price">
        <div class="uad-price"><span class="text-nowrap">2,40M Ft</span></div>
      </div>
    </li>
  </ul>
  <a href="/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html?offset=100">101 - 139</a>
  <a href="/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html?offset=200">201 - 210</a>
  <a href="/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html?offset=100">101 - 139</a>
  <a href="/aprok/hardver/videokartya/nvidia/geforce_40xx_sorozat/index.html?offset=100">Other cat</a>
</body>
</html>
"""


class ScraperTests(unittest.TestCase):
    def test_parse_price_huf(self) -> None:
        self.assertEqual(parse_price_huf("749 990 Ft"), 749990)
        self.assertEqual(parse_price_huf("2\xa0399\xa0990 Ft jegelve"), 2399990)
        self.assertEqual(parse_price_huf("2,40M Ft"), 2_400_000)
        self.assertEqual(parse_price_huf("2.5M Ft jegelve"), 2_500_000)
        self.assertIsNone(parse_price_huf("Keresem"))
        self.assertIsNone(parse_price_huf("Csere"))
        self.assertIsNone(parse_price_huf("0 Ft"))

    def test_parse_listings_deduplicates_and_strips_time(self) -> None:
        listings = parse_hardverapro_listings(SAMPLE_HTML)
        self.assertEqual(len(listings), 5)

        first = listings[0]
        self.assertEqual(first.listing_id, "1001")
        self.assertEqual(first.title, "Gainward GeForce RTX 5080 Phantom GS 16GB")
        self.assertEqual(first.price, 749990)
        self.assertEqual(first.url, "https://hardverapro.hu/apro/rtx_5080_test/friss.html")
        self.assertFalse(first.is_iced)
        self.assertTrue(first.is_featured)

        iced = listings[1]
        self.assertTrue(iced.is_iced)
        self.assertEqual(iced.price, 320000)

        wtb = listings[2]
        self.assertIsNone(wtb.price)

        rtx5090 = listings[4]
        self.assertEqual(rtx5090.listing_id, "1005")
        self.assertEqual(rtx5090.price, 2_399_990)

    def test_extract_pagination_urls_filters_category_and_sorts(self) -> None:
        urls = extract_pagination_urls(SAMPLE_HTML, base_url=DEFAULT_CATEGORY_URL)
        self.assertEqual(
            urls,
            [
                "https://hardverapro.hu/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html?offset=100",
                "https://hardverapro.hu/aprok/hardver/videokartya/nvidia/geforce_50xx_sorozat/index.html?offset=200",
            ],
        )


class FilterTests(unittest.TestCase):
    def test_detect_rtx50_model(self) -> None:
        self.assertEqual(detect_rtx50_model("GIGABYTE RTX 5050 OC 8GB"), "RTX 5050")
        self.assertEqual(detect_rtx50_model("Palit RTX 5060 Infinity 2 OC"), "RTX 5060")
        self.assertEqual(detect_rtx50_model("MSI RTX 5060 Ti 8GB VENTUS 2X"), "RTX 5060 Ti 8GB")
        self.assertEqual(detect_rtx50_model("ASUS PRIME RTX 5060 Ti OC 16G"), "RTX 5060 Ti 16GB")
        self.assertEqual(detect_rtx50_model("Gainward RTX 5060 ti Ghost"), "RTX 5060 Ti")
        self.assertEqual(detect_rtx50_model("MSI RTX5070TI INSPIRE 3X OC"), "RTX 5070 Ti")
        self.assertEqual(detect_rtx50_model("ASUS RTX 5070 PRIME"), "RTX 5070")
        self.assertEqual(detect_rtx50_model("ZOTAC RTX 5080 Solid"), "RTX 5080")
        self.assertEqual(detect_rtx50_model("ASUS ROG Astral RTX 5090 32GB"), "RTX 5090")
        # Ambiguous / wrong generation / collector ads
        self.assertIsNone(detect_rtx50_model("Eladó MSI GeForce GTX 1660 Super 6Gb"))
        self.assertIsNone(detect_rtx50_model("Nvidia RTX 5000-es széria 12.15"))
        self.assertIsNone(detect_rtx50_model("RTX 5060 / 5070 eladó"))

    def test_filter_listings_excludes_noise_iced_and_low_outliers(self) -> None:
        listings = [
            Listing("1", "RTX 5090 Astral", 2_500_000, "2 500 000 Ft", "https://ha/1"),
            Listing("2", "RTX 5090 Gaming", 2_400_000, "2 400 000 Ft", "https://ha/2"),
            Listing("3", "RTX 5090 TUF", 2_390_000, "2 390 000 Ft", "https://ha/3"),
            Listing("4", "RTX 5090 Master", 2_200_000, "2 200 000 Ft", "https://ha/4"),
            Listing("5", "RTX 5090 Bait", 950_000, "950 000 Ft", "https://ha/5"),  # < 60% of 2.39M
            Listing("6", "RTX 5090 Iced", 2_300_000, "2 300 000 Ft jegelve", "https://ha/6", is_iced=True),
            Listing("7", "RTX 5090 12VHPWR kábelek", 4_500, "4 500 Ft", "https://ha/7"),
            Listing("8", "RTX 5070 Keresem", None, "Keresem", "https://ha/8"),
            Listing("9", "RTX 5080 Csere", None, "Csere", "https://ha/9"),
            Listing("10", "GTX 1660 Super 6GB", 38_763, "38 763 Ft", "https://ha/10"),
            Listing("11", "RTX 5060 olcsó kamu", 50_000, "50 000 Ft", "https://ha/11"),
            Listing("12", "Nvidia RTX 5000-es széria 12.15", 161_900, "161 900 Ft", "https://ha/12"),
            # Real GPU sold with its original box must be KEPT
            Listing("13", "ASUS DUAL RTX 5060 8GB dobozában", 170_000, "170 000 Ft", "https://ha/13"),
        ]
        result = filter_listings(listings)
        valid_ids = [item.listing.listing_id for item in result.valid]
        self.assertEqual(valid_ids, ["1", "2", "3", "4", "13"])
        self.assertEqual(
            result.excluded_counts,
            {
                "price_outlier_low": 1,
                "iced": 1,
                "accessory_or_non_sale": 1,
                "non_numeric_price": 2,
                "unknown_or_multi_model": 2,
                "below_min_price": 1,
            },
        )


class StatsAndNotifierTests(unittest.TestCase):
    def test_daily_stats_deduplicates_across_runs_and_resets_next_day(self) -> None:
        day1_t1 = datetime(2026, 12, 28, 10, 0, tzinfo=BUDAPEST_TZ)
        day1_t2 = datetime(2026, 12, 28, 10, 15, tzinfo=BUDAPEST_TZ)
        day2_t1 = datetime(2026, 12, 29, 8, 0, tzinfo=BUDAPEST_TZ)

        run1 = filter_listings(
            [
                Listing("1", "RTX 5070 A", 300_000, "300 000 Ft", "https://ha/1"),
                Listing("2", "RTX 5070 B", 340_000, "340 000 Ft", "https://ha/2"),
            ]
        )
        res1 = update_daily_stats(run1, 2, {}, {}, now=day1_t1)
        self.assertTrue(res1.changed)
        self.assertEqual(res1.day_entry["overall"]["avg_price"], 320_000)
        self.assertEqual(res1.day_entry["by_model"]["RTX 5070"]["count"], 2)

        # Identical run should report changed=False
        res1_dup = update_daily_stats(run1, 2, res1.state, res1.history, now=day1_t2)
        self.assertFalse(res1_dup.changed)

        # New listing later the same day adds to unique daily pool
        run2 = filter_listings(
            [
                Listing("2", "RTX 5070 B", 340_000, "340 000 Ft", "https://ha/2"),
                Listing("3", "RTX 5080 C", 700_000, "700 000 Ft", "https://ha/3"),
            ]
        )
        res2 = update_daily_stats(run2, 2, res1.state, res1.history, now=day1_t2)
        self.assertTrue(res2.changed)
        self.assertEqual(res2.day_entry["overall"]["count"], 3)
        self.assertEqual(res2.day_entry["overall"]["min_price"], 300_000)
        self.assertEqual(res2.day_entry["overall"]["max_price"], 700_000)
        self.assertEqual(res2.day_entry["overall"]["median_price"], 340_000)

        # Next day resets daily pool while preserving history
        run3 = filter_listings(
            [Listing("4", "RTX 5060 D", 180_000, "180 000 Ft", "https://ha/4")]
        )
        res3 = update_daily_stats(run3, 1, res2.state, res2.history, now=day2_t1)
        self.assertEqual(sorted(res3.history["days"]), ["2026-12-28", "2026-12-29"])
        self.assertEqual(res3.day_entry["overall"]["count"], 1)

        csv_text = render_csv(res3.history)
        self.assertIn("2026-12-28,ALL,3,300000,700000", csv_text)
        self.assertIn("2026-12-29,RTX 5060,1,180000,180000", csv_text)

        md_text = render_markdown_report(res3.history)
        self.assertIn("Legfrissebb nap: 2026-12-29", md_text)
        self.assertIn("RTX 5060", md_text)

    def test_empty_scrape_raises_to_preserve_state(self) -> None:
        empty = filter_listings([])
        with self.assertRaises(ValueError):
            update_daily_stats(empty, 0, {}, {})

    def test_should_send_daily_summary_once_per_day_after_hour(self) -> None:
        before_hour = datetime(2026, 12, 28, 19, 45, tzinfo=BUDAPEST_TZ)
        at_hour = datetime(2026, 12, 28, 20, 0, tzinfo=BUDAPEST_TZ)
        self.assertFalse(should_send_daily_summary({}, now_local=before_hour, summary_hour=20))
        self.assertTrue(should_send_daily_summary({}, now_local=at_hour, summary_hour=20))
        self.assertFalse(
            should_send_daily_summary(
                {"last_notified_date": "2026-12-28"},
                now_local=at_hour,
                summary_hour=20,
            )
        )
        self.assertTrue(
            should_send_daily_summary(
                {"last_notified_date": "2026-12-28"},
                now_local=before_hour,
                summary_hour=20,
                force=True,
            )
        )

    def test_cli_persists_outputs_and_sends_forced_summary(self) -> None:
        sample_listings = [
            Listing("1", "RTX 5070 A", 310_000, "310 000 Ft", "https://ha/1"),
            Listing("2", "RTX 5080 B", 750_000, "750 000 Ft", "https://ha/2"),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            state_file = tmp / "state.json"
            history_file = tmp / "history.json"
            csv_file = tmp / "history.csv"
            report_file = tmp / "report.md"

            with (
                patch(
                    "hardverapro_monitor.cli.scrape_hardverapro_category",
                    return_value=sample_listings,
                ),
                patch("hardverapro_monitor.cli.notify_daily_summary") as mock_notify,
            ):
                rc = cli_main(
                    [
                        "--state-file",
                        str(state_file),
                        "--history-file",
                        str(history_file),
                        "--csv-file",
                        str(csv_file),
                        "--report-file",
                        str(report_file),
                        "--ntfy-topic",
                        "test-topic",
                        "--send-summary-now",
                    ]
                )
            self.assertEqual(rc, 0)
            mock_notify.assert_called_once()
            self.assertTrue(state_file.exists())
            self.assertTrue(history_file.exists())
            self.assertTrue(csv_file.exists())
            self.assertTrue(report_file.exists())
            saved_state = load_state(state_file)
            saved_history = load_history(history_file)
            self.assertEqual(saved_state["last_notified_date"], saved_state["current_date"])
            self.assertIn(saved_state["current_date"], saved_history["days"])
            summary = format_daily_summary(saved_history["days"][saved_state["current_date"]])
            self.assertIn("RTX 5070", summary)
            self.assertIn("RTX 5080", summary)


if __name__ == "__main__":
    unittest.main()
