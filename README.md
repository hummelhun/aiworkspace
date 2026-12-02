# PCX Videókártya Figyelő (`pcx.hu` -> `ntfy.sh`)

Automatikus figyelő alkalmazás, amely 15 percenként ellenőrzi a **PCX (`pcx.hu/videokartya`)** teljes videókártya kínálatát GitHub Actions segítségével, és **ntfy** push értesítést küld a telefonodra két független eseményre:

1. **Áresés figyelő (`PCX Price Monitor`):** ha egy termék ára az **előző futáshoz képest** legalább a megadott százalékkal (`DROP_PERCENT`, alapértelmezetten `10%`) csökken.
2. **Új videókártya figyelő (`PCX New GPU Monitor`):** ha egy korábban még nem látott videókártya kerül fel a PCX kínálatába.

## Működés

1. Lekéri a `https://www.pcx.hu/videokartya` kategóriaoldalt (alapból 120 termék egy kérésben).
2. Kiolvassa a termékek azonosítóját, nevét, linkjét, HUF árát és kosárba tehetőségét.
3. Összehasonlítja az aktuális listát az előző állapottal ([`data/state.json`](data/state.json) az áresés-figyelőhöz, [`data/new_gpu_state.json`](data/new_gpu_state.json) az új termékek figyelőjéhez).
4. Az első üres futás csak az alapállapotot rögzíti (riasztás nélkül), utána minden változásról kattintható terméklinkes `ntfy.sh` értesítést küld.

## Beállítás GitHub-on (1 perc)

1. Nyisd meg a repóban: **Settings → Secrets and variables → Actions**.
2. A **Secrets** fülön vedd fel a két csatornanevet:
   - **`NTFY_TOPIC`**: az áresés-figyelő ntfy csatornája
   - **`NTFY_NEW_GPU_TOPIC`**: az új videókártyák ntfy csatornája
3. *(Opcionális)* A **Variables** fülön létrehozhatsz egy `DROP_PERCENT` változót (pl. `10` vagy `15`), ha kódmódosítás nélkül szeretnéd átállítani az áresési küszöböt.
4. A repó **Actions** fülén mindkét workflow (**PCX Price Monitor** és **PCX New GPU Monitor**) 15 percenként automatikusan fut, és a **Run workflow** gombbal kézzel is bármikor elindítható.

## Paraméterek

| Környezeti változó | CLI opció | Alapértelmezett | Leírás |
| :--- | :--- | :--- | :--- |
| `MONITOR_MODE` | `--mode` | `price-drop` | Mód: `price-drop`, `new-gpu` vagy `both`. |
| `DROP_PERCENT` | `--drop-percent` | `10.0` | Minimum ennyi %-os áresés kell az előző futáshoz képest. |
| `NTFY_TOPIC` | `--ntfy-topic` | — | Az `ntfy.sh` csatornanév (`price-drop` / `new-gpu` módhoz). |
| `NTFY_NEW_GPU_TOPIC` | `--new-gpu-ntfy-topic` | — | Külön `ntfy.sh` csatornanév `both` (vagy `new-gpu`) módhoz. |
| `NTFY_BASE_URL` | `--ntfy-base-url` | `https://ntfy.sh` | Opcionális saját ntfy szerver URL. |
| `CATEGORY_URLS` | `--urls` | `https://www.pcx.hu/videokartya` | Vesszővel elválasztott PCX kategória URL-ek. |
| `STATE_FILE` | `--state-file` | `data/state.json` (`data/new_gpu_state.json`) | Az állapotfájl útvonala. |

## Helyi futtatás és tesztelés

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v

# Áresés-figyelő teszt értesítés
python main.py --ntfy-topic <csatornanev> --test-notify

# Új videókártya figyelő kézi futtatás
python main.py --mode new-gpu --ntfy-topic <uj_gpu_csatorna>
```
