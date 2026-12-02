# Descuentos — Personal Discount Radar

A lightweight, zero-build personal discount radar for Argentina. A Python scraper fetches active promotions, physical store locations, per-promo Galicia card rules, and zone-aware supermarket prices into `docs/data/`, and a static vanilla HTML/CSS/JS site in `docs/` lets you find the best usable discount for today in seconds on GitHub Pages.

## Sources Status

| Source | Status | Details |
| --- | --- | --- |
| **MODO** | Active | Server-rendered promos list at `https://www.modo.com.ar/promos`. City presence is inferred from the physical chain directory via brand normalization and aliases (`location_inferred: true`). |
| **Banco Galicia** | Active | Public catalog BFF (`promociones/catalogo`), physical store directory (`locales/fisicos`), home-city exact addresses (`promociones/local/{storeId}`), and incremental per-promo debit/credit card rules (`promociones/idPromocion/{promoId}`). |
| **Carrefour** | Active | Zone-aware VTEX scraper: discovers watchlist SKUs via `/api/catalog_system/pub/products/search`, resolves branch sellers via `/api/checkout/pub/regions`, and fetches real per-zone prices & stock via `/api/checkout/pub/orderForms/simulation?sc=1`. |
| **Mercado Pago** | Pending | `www.mercadopago.com.ar/beneficios` returns 404; `promociones.mercadopago.com.ar` does not resolve. |
| **Mercado Libre** | Pending | `/cupones` requires login; `api.mercadolibre.com/sites/MLA/search` returns 403 without auth. |
| **PedidosYa** | Pending | Returns 403 behind anti-bot protection. |

## Location Model & Carrefour Zones

The web UI uses **one unified city selector** in the header (default: **Corrientes, Corrientes**):

- **Galicia store directory**: fetched once per run and split into `docs/data/places/index.json` + lazy-loaded per-province files (`docs/data/places/<province-slug>.json`).
- **Home cities with exact addresses**: configured under `location.home_cities` in `config.json` (currently **Corrientes** and **Resistencia**). Store street addresses and local promo IDs are cached for 24 hours in `docs/data/places/details/<province>--<city>.json`.
- **MODO inferred presence**: MODO does not expose per-branch data, so chains matching physical stores in the selected city (including aliases like `ChangoMás` / `Changomas` / `HiperChangomas` and `La Anónima` / `Supermercados La Anonima`) are marked as estimated.
- **Carrefour zones**: automatically derived from the selected province via `location.province_to_carrefour_zone` (falling back to the default zone with a clear notice for unmapped provinces). Pre-configured zones:
  - `corrientes` (CP `3400`, default)
  - `caba` (CP `1425`)
  - `resistencia` (CP `3500`)
  - `rosario` (CP `2000`)
  - `cordoba` (CP `5000`)
  - `posadas` (CP `3300`)

### Adding a Carrefour Zone

Add an entry to `carrefour.zones` in `config.json` and map its province in `location.province_to_carrefour_zone`:

```json
{ "id": "salta", "label": "Salta", "postal_code": "4400" }
```

Then run `python3 -m scraper.main`.

## Galicia Debit vs Credit Cards

Galicia's catalog endpoint does not distinguish debit vs credit eligibility, so the scraper enriches each promo via `promociones/idPromocion/{promoId}` and caches normalized card acceptance (`debit`, `credit`, `premium`) in `docs/data/galicia_cards.json`:

- **Incremental backfill**: fetches uncached promo IDs and refreshes entries older than 7 days (`galicia.cards_cache_ttl_days`), capped at `300` requests per run (`galicia.cards_max_per_run`) with `>= 0.3s` delay. Home-city promos are always prioritized first.
- **Owner default card**: configured via `profile.galicia_cards` in `config.json` (defaults to `["debit_visa"]`). The web UI defaults `"Tu tarjeta Galicia"` to **Débito Visa** and stays overridable via the UI or URL (`?gcard=...`).

## Architecture

- `config.json` — Owner profile (`profile.galicia_cards`), location defaults & home cities, Galicia card cache settings, Carrefour watchlist & zones, polite delays, User-Agent, and output paths.
- `scraper/models.py` — `Promo` dataclass (`zone`, `store`, `is_online`, `location_inferred`, `cards`) and parsing helpers.
- `scraper/locations.py` — Brand normalization/aliases, Galicia store directory parser, 24h-cached home-city detail fetcher, and split `places/` writer.
- `scraper/sources/{modo,galicia,carrefour}.py` — Each source exposes live `fetch*` functions plus pure offline-testable parsers.
- `scraper/main.py` — Fault-isolated orchestrator (per-source and per-zone preservation on failure), `first_seen` / 24h `is_new` tracking, expiry filtering, location & card enrichment, and atomic compact JSON output.
- `scraper/notify.py` — No-op notification seam (`notify(new_promos)`) ready for future Telegram alerts.
- `docs/` — Mobile-first static web UI ("shelf tag" design: yellow price tags, Archivo font, light/dark). `docs/engine.js` holds the DOM-free `window.RadarEngine` (matching, filtering, sorting); `docs/app.js` holds state, URL/`localStorage` persistence and rendering.
- `.github/workflows/scrape.yml` — Scheduled every 30 minutes (plus manual dispatch) to refresh `docs/data/`.

## Data Contract (consumed by the web)

`docs/data/promos.json`: `generated_at`, `profile` (`payment_methods` the owner has, `galicia_cards`), `location`, `sources` (status per source, Carrefour per zone), `carrefour_files` (`zone → data/carrefour/<zone>.json`, lazy-loaded per selected zone) and `promos`.

Promo fields beyond the basics (`id`, `source`, `title`, `merchant`, `benefit`, `discount_pct`, `installments`, `payment_methods`, `days`, `valid_until`, `url`, `image`, `first_seen`, `is_new`):

- `promo_type`: `price_drop` | `multibuy` | `second_unit` | `payment_method` (bank/wallet/card promos).
- `deal`: `{label, buy, pay, second_unit_pct, max_units, combinable, online_only, requires_loyalty, starts, ends}` or `null`.
- `effective_pct`: real per-unit saving (3x2 → 33, 2do al 70% → 35, combined with any price drop). The UI sorts by it.
- `price`, `list_price` (Carrefour, ARS, per measurement unit), `zone`, `store`.
- `cards` (Galicia): `{debit, credit, premium}`; `premium` = exclusive to Galicia Eminent clients (hidden unless "Soy cliente Eminent").
- `is_online`, `location_inferred` (MODO chain presence estimated from Galicia's store directory), `merchant_key`.

Expiry decisions use Argentina's calendar day (UTC-3), not UTC.

## Running Locally

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Run the scraper:

```bash
python3 -m scraper.main
# Optional: override Galicia card fetches for this run (-1 unlimited, 0 skip)
python3 -m scraper.main --cards-limit 100
```

Run the test suite:

```bash
pytest
```

Preview the static web UI locally:

```bash
python3 -m http.server 8000 --directory docs
```

Then open <http://localhost:8000> in your browser.

## Enabling GitHub Pages

1. Push the repository to GitHub.
2. Go to **Settings -> Pages**.
3. Under **Build and deployment**, select **Deploy from a branch**.
4. Choose branch `main` and folder `/docs`, then click **Save**.
5. Make sure Actions have write access (already declared in `.github/workflows/scrape.yml` via `permissions: contents: write`) so scheduled runs can commit updated snapshots.
