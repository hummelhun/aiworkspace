# AGENTS.md – PCX GPU Monitors (`hummelhun/aiworkspace`)

## Project Overview
Automated monitors for the `pcx.hu` GPU category (`https://www.pcx.hu/videokartya`), running every 15 minutes via GitHub Actions (`*/15 * * * *`):
1. **Price-drop monitor** (`.github/workflows/monitor.yml`, state: `data/state.json`, secret: `NTFY_TOPIC`, threshold: `DROP_PERCENT` default `10%`).
2. **New-GPU monitor** (`.github/workflows/new-gpu-monitor.yml`, state: `data/new_gpu_state.json`, secret: `NTFY_NEW_GPU_TOPIC`).
3. **HardverApró RTX 50xx daily stats monitor** (`.github/workflows/hardverapro-monitor.yml`, state: `data/hardverapro_state.json`, history: `data/hardverapro_daily_stats.json`, CSV: `data/hardverapro_daily_stats.csv`, report: `docs/hardverapro_report.md`, secret: `NTFY_HARDVERAPRO_TOPIC`).

## Repository Structure
- `main.py` – PCX CLI entry point (adds `src/` to `sys.path`).
- `hardverapro_main.py` – HardverApró RTX 50xx CLI entry point.
- `src/pcx_monitor/scraper.py` – Fetches `pcx.hu` category HTML and extracts deduplicated `Product` entries (`div.obox[data-prod-iden]`, `itemprop="price"`, `data-statistic-depot`, `button.basket-insert`).
- `src/pcx_monitor/monitor.py` – Loads/saves state JSON, evaluates price drops relative to the previous run, and detects newly added `Product` entries (suppressing new-product alerts on initial empty baseline). Raises `ValueError` if 0 products are scraped to protect state.
- `src/pcx_monitor/notifier.py` – Sends `ntfy` push notifications for price drops and newly added GPUs (batches if >5 items in one run).
- `src/pcx_monitor/cli.py` – Argument and env var handling (`MONITOR_MODE`, `DROP_PERCENT`, `NTFY_TOPIC`, `NTFY_NEW_GPU_TOPIC`, `CATEGORY_URLS`, `STATE_FILE`).
- `src/hardverapro_monitor/scraper.py` – Scrapes all pages of the HardverApró RTX 50xx category using a single `requests.Session()` (required for `_tc=1` cookie pagination).
- `src/hardverapro_monitor/filters.py` – Detects RTX 50xx models (incl. 5060 Ti 8GB/16GB), excludes iced/non-sale/accessory/multi-model ads, applies absolute minimum (`100_000 Ft`) and per-model `< 60%` median outlier filters.
- `src/hardverapro_monitor/stats.py` – Aggregates unique daily listings in `Europe/Budapest`, persists JSON/CSV history, and generates `docs/hardverapro_report.md`.
- `src/hardverapro_monitor/notifier.py` – Sends a once-daily `ntfy.sh` summary after `HARDVERAPRO_SUMMARY_HOUR` (default `20`), reusing `pcx_monitor.notifier.send_ntfy_message`.
- `src/hardverapro_monitor/cli.py` – CLI and env var handling for the HardverApró monitor.
- `tests/test_monitor.py` – PCX `unittest` suite (9 tests).
- `tests/test_hardverapro.py` – HardverApró `unittest` suite.
- `.github/workflows/ci.yml` – Runs unit tests on `main` (ignores generated state/stats/report commits).
- `.github/workflows/monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` price-drop monitor.
- `.github/workflows/new-gpu-monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` new-GPU monitor.
- `.github/workflows/hardverapro-monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` HardverApró RTX 50xx stats monitor.

## Configuration (GitHub Actions)
- Repository Secrets: `NTFY_TOPIC`, `NTFY_NEW_GPU_TOPIC`, `NTFY_HARDVERAPRO_TOPIC`
- Repository Variables: `DROP_PERCENT` (default `10`), `HARDVERAPRO_MIN_PRICE_HUF` (default `100000`), `HARDVERAPRO_MIN_MEDIAN_RATIO` (default `0.6`), `HARDVERAPRO_SUMMARY_HOUR` (default `20`)

## Verification
Run unit tests with:
```bash
python -m unittest discover -s tests -v
```
