# LuggageDealsDaily

Static luggage and travel-accessory deals site owned by Amin Peracha. Built the same way as [ScentDealsDaily](https://github.com/Aministan/scentdealsdaily): one catalog, a Python build, and GitHub Pages.

Live site: https://luggagedealsdaily.com/

## What is in the catalog

`data/catalog.json` is the only place outbound product URLs live. Each product is keyed by id. `scripts/refresh_prices.py` re-reads the price from the plain merchant product URL and stores it only when that page shows a number. A blocked page or a page with no price keeps `price` null. The site hides a price older than 72 hours and says "Check today's price". It does not invent a number or a compare-at the merchant page did not show.

Pending Commission Junction merchants:

| Merchant | CJ advertiser | Stated rate | `cj_click_url` |
| --- | --- | --- | --- |
| Travelpro US | 5227635 | 5% | empty until approved |
| LEVEL8 | 6087891 | 10% | empty until approved |
| Horizn Studios | 5354360 | 6% | empty until approved |
| Stuart & Lau | 7777913 | not recorded | empty until approved |

Away, Monos, Samsonite, Tumi, Briggs & Riley, Béis, and Calpak are comparison pages. They are not affiliate links. Samsonite Freeform and Tumi have no verified product URL in this build, so those pages have no outbound button.

When a Commission Junction program is approved, set that merchant's `cj_click_url` to the CJ `https://…/click-…` URL. The build appends `sid` in the form `{pagetype}-{slug}-{placement}` and does not request the click host. A CJ product feed can fill `products[].feed.price`, `feed.currency`, `feed.sku`, and a plain `feed.url` on the merchant's own host.

ROAM Luggage is joined on Awin (advertiser `105119`, publisher `3177539`, stated commission 0–15%, 30-day cookie). `merchants.roam.awin_click_url` is the `cread.php` base. The build appends `ued` with the URL-encoded product page. Scripts do not request `awin1.com`. The catalog still stores the plain `roamluggage.com` product URL, which is the only URL a price or image script may open.

## Build

```bash
python3 scripts/test_links.py
python3 scripts/refresh_prices.py
python3 scripts/build.py
```

`refresh_prices.py` requests plain product URLs only. It does not request affiliate tracking hosts.

## Price check

`.github/workflows/refresh-prices.yml` runs every day at 11:00 UTC (06:00 US Eastern standard time) and on `workflow_dispatch`. It re-reads prices, rebuilds `site/`, commits `data/catalog.json` when a price changed, and deploys with GitHub Pages. Sitemap `lastmod` uses the catalog content date and each product's price-check date, not the build clock.

Defaults match the custom domain:

- `SITE_URL=https://luggagedealsdaily.com`
- `PATH_PREFIX` empty

The custom domain is configured in GitHub Pages settings. The build does not write a CNAME file.

Output is `site/` (pages, `sitemap.xml`, `robots.txt`, `llms.txt`, `feed.xml`).

## Deploy

`.github/workflows/pages.yml` runs on every push to `main`. It calls `actions/configure-pages` with `enablement: true`, builds `site/`, and deploys with GitHub Pages.
