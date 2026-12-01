# Descuentos — Personal Discount Radar

A lightweight, zero-build personal discount radar for Argentina. A Python scraper fetches active promotions and discounted supermarket products into `docs/data/promos.json`, and a static vanilla HTML/CSS/JS site in `docs/` lets you search, filter, and sort them on GitHub Pages.

## Sources Status

| Source | Status | Details |
| --- | --- | --- |
| **MODO** | Active | Server-rendered promos list at `https://www.modo.com.ar/promos`. |
| **Banco Galicia** | Active | Public catalog BFF (`loyalty.bff.bancogalicia.com.ar/api/portal/personalizacion/v1/promociones/catalogo`), paginated with polite delays. |
| **Carrefour** | Active | VTEX public product search API driven by the watchlist in `config.json`. Treats available items with `Price < ListPrice` as discounts. |
| **Mercado Pago** | Pending | `www.mercadopago.com.ar/beneficios` returns 404; `promociones.mercadopago.com.ar` does not resolve. |
| **Mercado Libre** | Pending | `/cupones` requires login; `api.mercadolibre.com/sites/MLA/search` returns 403 without auth. |
| **PedidosYa** | Pending | Returns 403 behind anti-bot protection. |

## Architecture

- `config.json` — Payment methods, Carrefour watchlist terms, polite delay (`>= 1s`), User-Agent, and output path.
- `scraper/models.py` — `Promo` dataclass and percentage/installment parsing helpers.
- `scraper/sources/{modo,galicia,carrefour}.py` — Each source exposes `fetch()` and a pure offline-testable `parse(raw)`.
- `scraper/main.py` — Runs all sources with fault isolation (a failing source logs the error and preserves its previous promos), preserves `first_seen` across runs, marks promos seen within the last 24 hours as `is_new`, drops expired promos, and writes `docs/data/promos.json`.
- `scraper/notify.py` — No-op notification seam (`notify(new_promos)`) ready for future Telegram alerts.
- `docs/` — Mobile-first static web UI (Spanish copy, light/dark mode, search, source & payment method chips, minimum discount slider, "solo nuevas" toggle, and sorting).
- `.github/workflows/scrape.yml` — Scheduled every 30 minutes (plus manual dispatch) to refresh `docs/data/promos.json`.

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
