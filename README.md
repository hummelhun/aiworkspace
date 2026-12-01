# PCX Videókártya Árfigyelő (`pcx.hu` -> `ntfy.sh`)

Automatikus árfigyelő alkalmazás, amely 15 percenként ellenőrzi a **PCX (`pcx.hu/videokartya`)** teljes videókártya kínálatát GitHub Actions segítségével, és **ntfy** push értesítést küld a telefonodra, ha egy termék ára az **előző futáshoz képest** legalább a megadott százalékkal (`DROP_PERCENT`, alapértelmezetten `10%`) csökken.

## Működés

1. Lekéri a `https://www.pcx.hu/videokartya` kategóriaoldalt (alapból 120 termék egy kérésben).
2. Kiolvassa a termékek azonosítóját, nevét, linkjét, HUF árát és kosárba tehetőségét.
3. Összehasonlítja az aktuális árakat a [`data/state.json`](data/state.json) fájlban tárolt **előző futás** áraival.
4. Ha valamelyik termék ára legalább `DROP_PERCENT`%-kal csökkent, push értesítést küld az `ntfy.sh` csatornára (kattintható terméklinkkel).
5. Frissíti és visszamenti a `data/state.json` fájlt a repóba a következő futáshoz.

## Beállítás GitHub-on (1 perc)

1. Nyisd meg a repóban: **Settings → Secrets and variables → Actions**.
2. A **Secrets** fülön hozz létre egy új repository secretet:
   - **Name:** `NTFY_TOPIC`
   - **Value:** a saját ntfy csatornád neve (pl. amit a telefonos appban beállítottál)
3. *(Opcionális)* A **Variables** fülön létrehozhatsz egy `DROP_PERCENT` változót (pl. `10` vagy `15`), ha kódmódosítás nélkül szeretnéd átállítani a küszöböt.
4. A repó **Actions** fülén ellenőrizd, hogy a workflow-k engedélyezve vannak-e, és a **PCX Price Monitor** workflow-t a **Run workflow** gombbal bármikor kézzel is elindíthatod (itt futásonként is megadhatsz egyedi százalékot).

## Paraméterek

| Környezeti változó | CLI opció | Alapértelmezett | Leírás |
| :--- | :--- | :--- | :--- |
| `DROP_PERCENT` | `--drop-percent` | `10.0` | Minimum ennyi %-os áresés kell az előző futáshoz képest a riasztáshoz. |
| `NTFY_TOPIC` | `--ntfy-topic` | — | Az `ntfy.sh` csatornanév (titokként javasolt megadni). |
| `NTFY_BASE_URL` | `--ntfy-base-url` | `https://ntfy.sh` | Opcionális saját ntfy szerver URL. |
| `CATEGORY_URLS` | `--urls` | `https://www.pcx.hu/videokartya` | Vesszővel elválasztott PCX kategória URL-ek. |
| `STATE_FILE` | `--state-file` | `data/state.json` | Az előző árakat tároló JSON fájl útvonala. |

## Helyi futtatás és tesztelés

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v

# Teszt értesítés küldése
python main.py --ntfy-topic <csatornanev> --test-notify

# Kézi ellenőrzés 10%-os küszöbbel
python main.py --ntfy-topic <csatornanev> --drop-percent 10
```
