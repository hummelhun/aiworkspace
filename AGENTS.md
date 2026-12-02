# AGENTS.md – PCX GPU Monitors (`hummelhun/aiworkspace`)

## Project Overview
Automated monitors for the `pcx.hu` GPU category (`https://www.pcx.hu/videokartya`), running every 15 minutes via GitHub Actions (`*/15 * * * *`):
1. **Price-drop monitor** (`.github/workflows/monitor.yml`, state: `data/state.json`, secret: `NTFY_TOPIC`, threshold: `DROP_PERCENT` default `10%`).
2. **New-GPU monitor** (`.github/workflows/new-gpu-monitor.yml`, state: `data/new_gpu_state.json`, secret: `NTFY_NEW_GPU_TOPIC`).

## Repository Structure
- `main.py` – CLI entry point (adds `src/` to `sys.path`).
- `src/pcx_monitor/scraper.py` – Fetches `pcx.hu` category HTML and extracts deduplicated `Product` entries (`div.obox[data-prod-iden]`, `itemprop="price"`, `data-statistic-depot`, `button.basket-insert`).
- `src/pcx_monitor/monitor.py` – Loads/saves state JSON, evaluates price drops relative to the previous run, and detects newly added `Product` entries (suppressing new-product alerts on initial empty baseline). Raises `ValueError` if 0 products are scraped to protect state.
- `src/pcx_monitor/notifier.py` – Sends `ntfy` push notifications for price drops and newly added GPUs (batches if >5 items in one run).
- `src/pcx_monitor/cli.py` – Argument and env var handling (`MONITOR_MODE`, `DROP_PERCENT`, `NTFY_TOPIC`, `NTFY_NEW_GPU_TOPIC`, `CATEGORY_URLS`, `STATE_FILE`).
- `tests/test_monitor.py` – `unittest` suite (9 tests).
- `.github/workflows/ci.yml` – Runs unit tests on `main` (ignores state file commits).
- `.github/workflows/monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` price-drop monitor.
- `.github/workflows/new-gpu-monitor.yml` – Scheduled (`*/15 * * * *`) + `workflow_dispatch` new-GPU monitor.

## Configuration (GitHub Actions)
- Repository Secrets: `NTFY_TOPIC`, `NTFY_NEW_GPU_TOPIC`
- Repository Variable: `DROP_PERCENT` (optional, defaults to `10`)

## Verification
Run unit tests with:
```bash
python -m unittest discover -s tests -v
```
