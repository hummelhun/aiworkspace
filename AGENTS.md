# AGENTS.md – PCX GPU Price Monitor (`hummelhun/aiworkspace`)

## Project Overview
Automated price-drop monitor for the `pcx.hu` GPU category (`https://www.pcx.hu/videokartya`). Runs every 15 minutes via GitHub Actions (`*/15 * * * *`), compares current prices against the previous run stored in `data/state.json`, and sends push notifications via `ntfy` when a product's price drops by at least `DROP_PERCENT` (default: `10%`).

## Repository Structure
- `main.py` – CLI entry point (adds `src/` to `sys.path`).
- `src/pcx_monitor/scraper.py` – Fetches `pcx.hu` category HTML and extracts deduplicated `Product` entries (`div.obox[data-prod-iden]`, `itemprop="price"`, `data-statistic-depot`, `button.basket-insert`).
- `src/pcx_monitor/monitor.py` – Loads/saves `data/state.json` and evaluates price drops relative to the previous run. Raises `ValueError` if 0 products are scraped to protect state.
- `src/pcx_monitor/notifier.py` – Sends `ntfy` push notifications (batches if >5 drops in one run).
- `src/pcx_monitor/cli.py` – Argument and env var handling (`DROP_PERCENT`, `NTFY_TOPIC`, `CATEGORY_URLS`, `STATE_FILE`).
- `tests/test_monitor.py` – `unittest` suite (6 tests).
- `.github/workflows/ci.yml` – Runs unit tests on `main` (ignores `data/state.json` commits).
- `.github/workflows/monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` monitor job that commits updated `data/state.json` back to `main`.

## Configuration (GitHub Actions)
- Repository Secret: `NTFY_TOPIC` (required for push notifications)
- Repository Variable: `DROP_PERCENT` (optional, defaults to `10`)

## Verification
Run unit tests with:
```bash
python -m unittest discover -s tests -v
```
