# Merchants

Outbound links are only the URLs in `data/catalog.json`.

Commission Junction applications are pending. Until `merchants.<id>.cj_click_url` is set, a CJ merchant's button is the merchant's own https product page. The shopper id (`{pagetype}-{slug}-{placement}`) is stored on the anchor as `data-sid` and is added to the query string only after a CJ click URL is configured.

ROAM Luggage is joined on Awin. Its buttons are text-built deep links:

`https://www.awin1.com/cread.php?awinmid=105119&awinaffid=3177539&ued=` plus the URL-encoded `https://www.roamluggage.com/products/…` page.

The catalog stores that plain product URL. `awin_click_url` on the merchant is only the `cread.php` base. Scripts must not request `anrdoezrs.net`, `jdoqocy.com`, `tkqlhce.com`, `dpbolvw.net`, `kqzyfj.com`, `emjcd.com`, `awin1.com`, or `linksynergy.com`.

Horizn Studios prices are euros because that shop's public cart currency is EUR. They are not converted to dollars.

No Amazon, eBay, Walmart, Nordstrom Rack, or Sephora links.
