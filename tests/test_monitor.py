"""Unit tests for the PCX GPU price-drop and new-GPU monitors."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pcx_monitor.cli import main as cli_main
from pcx_monitor.monitor import PriceDrop, evaluate_price_drops, load_state, save_state
from pcx_monitor.notifier import notify_new_products, notify_price_drops
from pcx_monitor.scraper import Product, parse_pcx_products

SAMPLE_HTML = """
<html>
<body>
  <div class="obox" data-prod-iden="685830"
       data-statistic-depot='{"data":{"products":{"name":"Sapphire Radeon RX9060 XT 16GB","id":"685830","price":"295489.63"}}}'>
    <div class="ibox" itemprop itemscope itemtype="http://schema.org/Product">
      <a class="prod-name" href="/sapphire-radeon-rx9060-xt-685830">
        Sapphire Radeon RX9060 XT 16GB
      </a>
      <div class="prod-price real-price" itemprop="offers" itemscope itemtype="http://schema.org/Offer">
        <span class="amount">295 490 <meta content="295489.63" itemprop="price"></span>
      </div>
      <div class="prod-basket">
        <button class="basket-insert"><span>Kosárba</span></button>
      </div>
    </div>
  </div>
  <!-- Duplicate ID from carousel/promo should be deduplicated -->
  <div class="obox" data-prod-iden="685830">
    <div class="ibox">
      <a class="prod-name" href="/sapphire-radeon-rx9060-xt-685830">Sapphire Radeon RX9060 XT 16GB</a>
      <div class="prod-price real-price"><span class="amount">295 490 <meta content="295489.63" itemprop="price"></span></div>
      <button class="basket-insert"><span>Kosárba</span></button>
    </div>
  </div>
  <div class="obox" data-prod-iden="711281">
    <div class="ibox">
      <a class="prod-name" href="/asus-dual-rtx-5060-711281">ASUS DUAL RTX 5060 8G OC</a>
      <div class="prod-price real-price"><span class="amount">200 000</span></div>
    </div>
  </div>
</body>
</html>
"""


class ScraperTests(unittest.TestCase):
    def test_parse_pcx_products_deduplicates_and_parses_fields(self) -> None:
        products = parse_pcx_products(SAMPLE_HTML)
        self.assertEqual(len(products), 2)

        first = products[0]
        self.assertEqual(first.product_id, "685830")
        self.assertEqual(first.name, "Sapphire Radeon RX9060 XT 16GB")
        self.assertEqual(first.price, 295490)
        self.assertEqual(first.url, "https://www.pcx.hu/sapphire-radeon-rx9060-xt-685830")
        self.assertTrue(first.in_stock)

        second = products[1]
        self.assertEqual(second.product_id, "711281")
        self.assertEqual(second.price, 200000)
        self.assertFalse(second.in_stock)


class MonitorTests(unittest.TestCase):
    def test_first_run_initializes_baseline_without_alerts(self) -> None:
        products = [
            Product("1", "GPU A", 100000, "https://www.pcx.hu/a", True),
            Product("2", "GPU B", 200000, "https://www.pcx.hu/b", True),
        ]
        result = evaluate_price_drops(products, {"updated_at": None, "products": {}}, 10.0, now_iso="2026-12-01T22:00:00Z")
        self.assertEqual(result.total_products, 2)
        self.assertEqual(result.new_products, 2)
        self.assertEqual(result.drops, [])
        self.assertEqual(result.added_products, [])
        self.assertTrue(result.baseline_initialized)
        self.assertEqual(result.state["products"]["1"]["price"], 100000)

    def test_detects_drop_at_or_above_threshold_only(self) -> None:
        prev_state = {
            "updated_at": "2026-12-01T21:45:00Z",
            "products": {
                "1": {"name": "GPU A", "price": 100000, "url": "https://www.pcx.hu/a"},
                "2": {"name": "GPU B", "price": 100000, "url": "https://www.pcx.hu/b"},
                "3": {"name": "GPU C", "price": 100000, "url": "https://www.pcx.hu/c"},
            },
        }
        current = [
            Product("1", "GPU A", 90100, "https://www.pcx.hu/a", True),  # -9.9%
            Product("2", "GPU B", 90000, "https://www.pcx.hu/b", True),  # -10.0%
            Product("3", "GPU C", 75000, "https://www.pcx.hu/c", True),  # -25.0%
        ]
        result = evaluate_price_drops(current, prev_state, 10.0, now_iso="2026-12-01T22:00:00Z")
        self.assertEqual([d.product_id for d in result.drops], ["3", "2"])
        self.assertEqual(result.drops[0].drop_percent, 25.0)
        self.assertEqual(result.drops[1].drop_percent, 10.0)
        second = evaluate_price_drops(current, result.state, 10.0, now_iso="2026-12-01T22:15:00Z")
        self.assertEqual(second.drops, [])

    def test_detects_newly_added_products_after_baseline_only_once(self) -> None:
        prev_state = {
            "updated_at": "2026-12-02T20:00:00Z",
            "products": {
                "1": {"name": "GPU A", "price": 100000, "url": "https://www.pcx.hu/a"},
            },
        }
        current = [
            Product("1", "GPU A", 100000, "https://www.pcx.hu/a", True),
            Product("2", "GPU B New", 250000, "https://www.pcx.hu/b", True),
        ]
        result = evaluate_price_drops(current, prev_state, 10.0, now_iso="2026-12-02T20:15:00Z")
        self.assertFalse(result.baseline_initialized)
        self.assertEqual([p.product_id for p in result.added_products], ["2"])

        third = evaluate_price_drops(current, result.state, 10.0, now_iso="2026-12-02T20:30:00Z")
        self.assertEqual(third.added_products, [])

    def test_empty_scrape_raises_and_preserves_state(self) -> None:
        with self.assertRaises(ValueError):
            evaluate_price_drops([], {"products": {"1": {"price": 100000}}}, 10.0)

    def test_state_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "state.json"
            self.assertEqual(load_state(path), {"updated_at": None, "products": {}})
            payload = {"updated_at": "2026-12-01T22:00:00Z", "products": {"1": {"price": 123456}}}
            save_state(path, payload)
            self.assertEqual(load_state(path), payload)


class NotifierTests(unittest.TestCase):
    @patch("pcx_monitor.notifier.send_ntfy_message")
    def test_batches_notifications_when_more_than_five_drops(self, mock_send) -> None:
        drops = [
            PriceDrop(str(i), f"GPU {i}", f"https://www.pcx.hu/{i}", 100000, 80000, 20.0 - i, True)
            for i in range(7)
        ]
        sent = notify_price_drops(drops, "test-topic", max_individual=3)
        self.assertEqual(sent, 4)
        self.assertEqual(mock_send.call_count, 4)

    @patch("pcx_monitor.notifier.send_ntfy_message")
    def test_notify_new_products_individual_and_batched(self, mock_send) -> None:
        few = [Product(str(i), f"New GPU {i}", 300000, f"https://www.pcx.hu/{i}", True) for i in range(2)]
        self.assertEqual(notify_new_products(few, "pcxaddnewgpu"), 2)
        self.assertEqual(mock_send.call_count, 2)

        mock_send.reset_mock()
        many = [Product(str(i), f"New GPU {i}", 300000, f"https://www.pcx.hu/{i}", True) for i in range(6)]
        self.assertEqual(notify_new_products(many, "pcxaddnewgpu", max_individual=3), 4)
        self.assertEqual(mock_send.call_count, 4)


class CliTests(unittest.TestCase):
    @patch("pcx_monitor.cli.notify_new_products", return_value=1)
    @patch("pcx_monitor.cli.scrape_categories")
    def test_cli_new_gpu_mode_notifies_and_updates_state(self, mock_scrape, mock_notify) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "new_gpu_state.json"
            save_state(
                state_path,
                {
                    "updated_at": "2026-12-02T20:00:00Z",
                    "products": {"1": {"name": "GPU A", "price": 100000, "url": "https://www.pcx.hu/1"}},
                },
            )
            mock_scrape.return_value = [
                Product("1", "GPU A", 100000, "https://www.pcx.hu/1", True),
                Product("2", "GPU B", 350000, "https://www.pcx.hu/2", True),
            ]
            exit_code = cli_main(
                [
                    "--mode",
                    "new-gpu",
                    "--state-file",
                    str(state_path),
                    "--ntfy-topic",
                    "pcxaddnewgpu",
                ]
            )
            self.assertEqual(exit_code, 0)
            mock_notify.assert_called_once()
            self.assertEqual(mock_notify.call_args[0][1], "pcxaddnewgpu")
            saved = load_state(state_path)
            self.assertIn("2", saved["products"])


if __name__ == "__main__":
    unittest.main()
