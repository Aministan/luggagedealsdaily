#!/usr/bin/env python3
"""Render data/catalog.json into site/.

SITE_URL and PATH_PREFIX set the public origin. The live site is
https://luggagedealsdaily.com/ (SITE_URL=https://luggagedealsdaily.com,
PATH_PREFIX empty). No CNAME file is written; the custom domain stays in
GitHub Pages settings.
"""
import datetime
import html
import json
import os
import re
import shutil
import urllib.parse
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

import links

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "site")
CATALOG = json.load(open(os.path.join(ROOT, "data", "catalog.json"), encoding="utf-8"))
NAME = CATALOG["site_name"]
OWNER = CATALOG["owner"]
CHECKED = CATALOG.get("price_checked") or CATALOG["updated"]
CONTENT_UPDATED = CATALOG.get("content_updated") or CATALOG["updated"]
if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(CONTENT_UPDATED)):
    raise SystemExit(f"content_updated is not a date: {CONTENT_UPDATED}")
FRESH_HOURS = 72
EASTERN = ZoneInfo("America/New_York")
PAGE_LASTMOD = {}
MERCHANTS = CATALOG["merchants"]
PRODUCTS = CATALOG["products"]
BY_ID = {p["id"]: p for p in PRODUCTS}
OUTBOUND = CATALOG["outbound"]

# Page-scoped LEVEL8 affiliate links for five approved suitcases: the
# comparison, product and related cards, LEVEL8 brand page, homepage,
# categories, price-sorted lists, and gifts (not the archive). Never set a merchant-level
# awin_click_url, or tracking would also hit Road Runner and packing cubes.
# Exact Awin-generated deep links (LEVEL8 Cases 94771, publisher 3177539).
LEVEL8_VS_AWAY_SLUG = "level8-voyageur-vs-away"
LEVEL8_VS_AWAY_PRODUCT_ID = "level8-voyageur-carry-on-20"
LEVEL8_AWIN_URLS = {
    "level8-voyageur-carry-on-20": "https://www.awin1.com/cread.php?awinmid=94771&awinaffid=3177539&ued=https%3A%2F%2Fwww.level8cases.com%2Fproducts%2Fvoyageur-carry-on-20",
    "level8-voyageur-checked-28": "https://www.awin1.com/cread.php?awinmid=94771&awinaffid=3177539&ued=https%3A%2F%2Fwww.level8cases.com%2Fproducts%2Flarge-luggage-with-wide-handle-level8-voyageur",
    "level8-luminous-carry-on-20": "https://www.awin1.com/cread.php?awinmid=94771&awinaffid=3177539&ued=https%3A%2F%2Fwww.level8cases.com%2Fproducts%2Felegance-20-luggage",
    "level8-luminous-checked-24": "https://www.awin1.com/cread.php?awinmid=94771&awinaffid=3177539&ued=https%3A%2F%2Fwww.level8cases.com%2Fproducts%2Felegance-luggage-24",
    "level8-hegent-carry-on-20": "https://www.awin1.com/cread.php?awinmid=94771&awinaffid=3177539&ued=https%3A%2F%2Fwww.level8cases.com%2Fproducts%2Fhegent-carry-on-luggage-20",
}
LEVEL8_VS_AWAY_AWIN_URL = LEVEL8_AWIN_URLS[LEVEL8_VS_AWAY_PRODUCT_ID]

BASE = os.environ.get("SITE_URL", "https://luggagedealsdaily.com").strip()
_parts = urllib.parse.urlsplit(BASE)
BASE = urllib.parse.urlunsplit((_parts.scheme, _parts.netloc.lower(), _parts.path.rstrip("/"), "", "")).rstrip("/")
PREFIX = os.environ.get("PATH_PREFIX", "").strip()
if PREFIX in ("", "/"):
    PREFIX = ""
else:
    PREFIX = "/" + PREFIX.strip("/")

e = html.escape
CTX = {"type": "site", "slug": ""}
PAGES = []  # (path, title, desc) indexable
FEED = []


def use_sid(typ, slug=""):
    CTX["type"] = links.sid_part(typ) or "site"
    CTX["slug"] = links.sid_part(slug)


def sid(placement, product=""):
    return links.make_sid(CTX["type"], CTX["slug"], placement, product=product)


def abs_url(path):
    path = path.strip("/")
    if not path:
        return f"{BASE}{PREFIX}/"
    return f"{BASE}{PREFIX}/{path}/"


def site_href(path):
    path = path.strip("/")
    if not path:
        return f"{PREFIX}/" if PREFIX else "/"
    return f"{PREFIX}/{path}/"


def money(product):
    price = resolved_price(product)
    if price is None:
        return None
    currency = resolved_currency(product)
    if currency == "USD":
        return f"${price:,.2f}"
    if currency == "EUR":
        return f"€{price:,.2f}"
    raise SystemExit(f"{product['id']}: currency {currency}")


def parse_checked(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def price_is_fresh(product):
    """A stored price is shown only when it was read within the last 72 hours."""
    if product.get("price_status") not in (None, "shown"):
        return False
    dt = parse_checked(product.get("price_checked"))
    if dt is None:
        return False
    return datetime.datetime.now(timezone.utc) - dt <= timedelta(hours=FRESH_HOURS)


def resolved_price(product):
    if not price_is_fresh(product):
        return None
    feed = product.get("feed") or {}
    if isinstance(feed.get("price"), (int, float)) and not isinstance(feed.get("price"), bool):
        if feed.get("currency") in ("USD", "EUR") and feed["price"] > 0:
            return round(float(feed["price"]), 2)
    price = product.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0:
        return round(float(price), 2)
    return None


def resolved_currency(product):
    feed = product.get("feed") or {}
    if isinstance(feed.get("price"), (int, float)) and not isinstance(feed.get("price"), bool) and feed.get("currency"):
        return feed["currency"]
    return product.get("currency")


def compare_at(product):
    """Only a compare-at that is higher than the price we are showing."""
    if product.get("compare_at_suppressed"):
        return None
    price = resolved_price(product)
    raw = product.get("compare_at")
    if price is None or not isinstance(raw, (int, float)) or isinstance(raw, bool):
        return None
    if float(raw) <= price:
        return None
    return round(float(raw), 2)


def compare_text(product):
    raw = compare_at(product)
    if raw is None:
        return None
    currency = resolved_currency(product)
    if currency == "USD":
        return f"${raw:,.2f}"
    if currency == "EUR":
        return f"€{raw:,.2f}"
    return None


def pct_off(product):
    raw = compare_at(product)
    price = resolved_price(product)
    if raw is None or price is None:
        return None
    return round((1 - price / raw) * 100)


def display_name(product):
    brand = product["brand"].strip()
    line = (product.get("line") or "").strip()
    name = product["name"].strip()
    bits = [brand]
    blob = brand.lower()
    if line and line.lower() not in blob and line.lower() not in name.lower():
        bits.append(line)
        blob = f"{blob} {line.lower()}"
    if name.lower() not in blob:
        bits.append(name)
    return " ".join(bits)


def merchant_name(product):
    return MERCHANTS[product["merchant"]]["name"]


def plain_product_url(product):
    """Merchant product URL after an optional CJ-feed replacement. Never a tracking URL."""
    feed = product.get("feed") or {}
    candidate = feed.get("url") or product.get("url")
    if not candidate:
        return None
    if links.is_tracking_url(candidate) or links.is_banned_url(candidate):
        if feed.get("url") and not links.is_tracking_url(product.get("url") or "") and product.get("url"):
            return product["url"]
        return None
    merchant = MERCHANTS[product["merchant"]]
    home = merchant.get("homepage")
    if home:
        home_host = links.host_of(home)
        if home_host and not links.host_is(links.host_of(candidate), home_host):
            raise SystemExit(f"{product['id']}: product URL host is not {home_host}")
    return candidate


def outbound(product, placement):
    url = plain_product_url(product)
    if not url:
        return None, sid(placement, "" if CTX["type"] == "deal" else product["id"])
    merchant = MERCHANTS[product["merchant"]]
    placement_sid = sid(placement, "" if CTX["type"] == "deal" else product["id"])
    if product["id"] in LEVEL8_AWIN_URLS and (
        CTX["type"] in ("home", "cat", "best", "gifts", "deal")
        or (CTX["type"] == "vs" and CTX["slug"] == LEVEL8_VS_AWAY_SLUG
            and product["id"] == LEVEL8_VS_AWAY_PRODUCT_ID)
        or (CTX["type"] == "brand" and CTX["slug"] == "level8")
    ):
        return LEVEL8_AWIN_URLS[product["id"]], placement_sid
    affiliate = product.get("role") == "affiliate"
    href = links.outbound_href(
        url,
        placement_sid,
        merchant.get("cj_click_url"),
        affiliate=affiliate,
        awin_click_url=merchant.get("awin_click_url"),
    )
    return href, placement_sid


def stock_flag(product):
    if product.get("in_stock") is not False:
        return ""
    return f"<span class='meta'>Out of stock (sold out) on the maker page when checked {e(checked_label(product))}.</span>"


def ext_a(product, placement, label, cls="btn"):
    if product.get("in_stock") is False:
        return stock_flag(product)
    href, placement_sid = outbound(product, placement)
    if not href:
        return ""
    paid = href in LEVEL8_AWIN_URLS.values()
    rel = "nofollow sponsored noopener" if paid else links.rel_for(href)
    klass = f' class="{cls}"' if cls else ""
    anchor = (
        f'<a{klass} rel="{rel}" target="_blank" data-sid="{e(placement_sid)}" '
        f'href="{e(href)}">{label}</a>'
    )
    # FTC proximity: identify the exact paid button, not only the page.
    return anchor + ' <span class="paid-link">Paid link</span>' if paid else anchor


def level8_disclosure(products, extra=""):
    """Paid-link disclosure only when an approved LEVEL8 suitcase is shown."""
    if not any(product["id"] in LEVEL8_AWIN_URLS for product in products):
        return ""
    return (
        "<p class='meta'>Disclosure: some LEVEL8 suitcase buttons on this "
        "page are affiliate links, and we earn a commission from LEVEL8 if "
        "you buy through one. Other product buttons on this page are plain "
        f"links and do not pay us.{extra}</p>"
    )


def button_label(product):
    if resolved_price(product) is None:
        return "Check today's price"
    if product.get("role") == "affiliate":
        return f"Buy at {e(merchant_name(product))}"
    return f"See it on {e(merchant_name(product))}"


def checked_label(product):
    raw = None
    if isinstance(product, dict):
        raw = product.get("price_checked") or product.get("checked")
    raw = raw or CHECKED
    dt = parse_checked(raw)
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    if dt is not None:
        dt = dt.astimezone(EASTERN)
        return f"{months[dt.month - 1]} {dt.day}, {dt.year}"
    year, month, day = str(raw).split("T", 1)[0].split("-")
    return f"{months[int(month) - 1]} {int(day)}, {year}"


def date_of(value):
    dt = parse_checked(value)
    if dt is None:
        text = str(value or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text
        return None
    return dt.astimezone(EASTERN).date().isoformat()


def hub_lastmod(products=None):
    # Only a dated product check is evidence for this page. Do not fall back
    # to the catalog-wide content date, which may not describe the page.
    dates = []
    for product in products or []:
        found = date_of(product.get("price_checked") or product.get("checked"))
        if found:
            dates.append(found)
    return max(dates) if dates else None



# Brand mark: gold carry-on (telescoping handle, ribs, wheels) on the navy
# header; favicon is the same mark on a navy rounded square for light tabs.
LOGO_SVG = (
    '<svg class="logo-mark" width="28" height="28" viewBox="0 0 32 32" '
    'fill="none" stroke="#e2c48a" stroke-width="2" stroke-linecap="round" '
    'aria-hidden="true" focusable="false">'
    '<path d="M11 3h10"/><path d="M13.5 3v4M18.5 3v4"/>'
    '<rect x="7" y="7" width="18" height="19" rx="3"/>'
    '<path d="M12.5 10.5v12M19.5 10.5v12" stroke-width="1.6"/>'
    '<circle cx="11.5" cy="28.6" r="1.7" fill="#e2c48a" stroke="none"/>'
    '<circle cx="20.5" cy="28.6" r="1.7" fill="#e2c48a" stroke="none"/></svg>'
)
FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="14" fill="#14324a"/>'
    '<g fill="none" stroke="#e2c48a" stroke-width="3.4" stroke-linecap="round">'
    '<path d="M22 9h20"/><path d="M26.5 9v6M37.5 9v6"/>'
    '<rect x="16" y="15" width="32" height="35" rx="6"/>'
    '<path d="M27 20v25M37 20v25" stroke-width="2.8"/></g>'
    '<circle cx="23" cy="54.5" r="2.8" fill="#e2c48a"/>'
    '<circle cx="41" cy="54.5" r="2.8" fill="#e2c48a"/></svg>\n'
)

CSS = """
*{box-sizing:border-box}
html{font-family:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
body{margin:0;font-family:inherit;font-size:16px;line-height:1.5;color:#1c2430;background:#f6f3ee}
button,input,table,th,td{font-family:inherit}
a{color:#1f4e79}
header{background:#14324a;color:#fff;padding:14px 16px;display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px}
header a{color:#fff;text-decoration:none}
.logo{font-weight:800;font-size:20px;letter-spacing:-.4px;margin-right:auto;display:inline-flex;align-items:center;gap:8px}.logo span{color:#e2c48a}.logo svg{flex:none;display:block}
.nav-toggle{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.nav-burger{display:none}
nav{display:flex;gap:14px;flex-wrap:wrap;font-size:14px}
main{max-width:1100px;margin:0 auto;padding:16px}
h1{font-size:28px;line-height:1.2;margin:8px 0}
h2{font-size:22px;line-height:1.25}
.sub{color:#5c6772;margin:0 0 14px}
.lead-offer{background:#fff;border:1px solid #e4ddd2;border-radius:14px;padding:14px 16px;margin:0 0 14px;position:sticky;top:0;z-index:20;box-shadow:0 2px 10px rgba(20,50,74,.08)}
.lead-offer .btn{margin-top:8px;max-width:360px}
.price{font-size:28px;font-weight:800}
.was{color:#7b736a;text-decoration:line-through;margin-left:8px;font-size:16px}
.badge{display:inline-block;background:#14324a;color:#fff;border-radius:6px;padding:1px 7px;font-size:13px;font-weight:700;margin-left:6px}
.meta{font-size:13px;color:#6c655d}
.btn{display:inline-block;text-align:center;background:#14324a;color:#fff;border-radius:10px;padding:12px 16px;text-decoration:none;font-weight:700}
.paid-link{display:inline-block;font-size:13px;font-weight:700;color:#5c564e;margin:6px 0 0 6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px}
.card{background:#fff;border:1px solid #e4ddd2;border-radius:14px;padding:12px;display:flex;flex-direction:column;min-width:0}
.card img{display:block;width:100%;height:auto;aspect-ratio:1/1;object-fit:contain;object-position:center;background:#fff;border-radius:10px;margin:0 0 10px}
.brand{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#7a7480}
.nm{font-weight:650;margin:2px 0 6px}
.nm a{color:inherit;text-decoration:none}
.card .btn{margin-top:auto}
img.thumb{display:block;width:72px;height:72px;aspect-ratio:1/1;object-fit:contain;object-position:center;background:#fff;border-radius:8px}
td.thumb,th.thumb{width:88px;padding:8px;vertical-align:middle;background:#fff}
.box{background:#fff;border:1px solid #e4ddd2;border-radius:14px;padding:16px;margin:18px 0}
.hero-photo{background:#fff;border:1px solid #e4ddd2;border-radius:14px;padding:12px;margin:0 0 16px}
.hero-photo img{display:block;width:min(100%,420px);height:auto;aspect-ratio:1/1;object-fit:contain;object-position:center;background:#fff;border-radius:10px}
table{width:100%;border-collapse:collapse;background:#fff}
th,td{text-align:left;padding:10px;border-bottom:1px solid #eee;vertical-align:top}
.chips a{display:inline-block;margin:4px;padding:4px 10px;border-radius:99px;background:#fff;border:1px solid #e3ddd6;text-decoration:none;font-size:14px}
.bf-banner{background:#14324a;color:#fff;border-radius:14px;padding:14px 16px;margin:0 0 16px}
.bf-banner a{color:#fff}
.bf-banner .btn{background:#e2c48a;color:#14324a;margin-top:8px}
header a.nav-bf{background:#e2c48a;color:#14324a;border-radius:999px;padding:2px 10px;font-weight:800}
footer{max-width:1100px;margin:20px auto;padding:16px;font-size:13px;color:#5c564e}
.crumbs{font-size:13px;color:#6c655d;margin:0 0 8px}
.crumbs a{text-decoration:none}
@media(max-width:640px){
  header{padding:8px 12px}
  .nav-burger{display:inline-flex;flex-direction:column;justify-content:center;gap:5px;width:44px;height:44px;cursor:pointer}
  .nav-burger span{display:block;width:20px;height:2px;background:#fff;border-radius:1px}
  nav{display:none;flex-basis:100%;flex-direction:column;gap:12px;padding:4px 0 8px}
  .nav-toggle:checked ~ nav{display:flex}
  nav a{padding:4px 0}
  main{padding:10px 12px}
  h1{font-size:22px}
  .price{font-size:24px}
  .grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .card{padding:10px}
  .card .btn{padding:10px 8px;font-size:14px}
  table.stack,table.stack thead,table.stack tbody,table.stack tr,table.stack th,table.stack td{display:block;width:100%}
  table.stack thead{display:none}
  table.stack tr{border-bottom:1px solid #eee;padding:8px 0}
  table.stack th,table.stack td{border:0;text-align:left;padding:2px 10px}
  table.stack th{color:#6c655d;font-size:13px;padding-top:8px}
  table.stack td[data-label]:not([data-label=""])::before{content:attr(data-label);display:block;margin-top:6px;font-weight:700;font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:#6c655d}
  td.thumb,th.thumb{width:auto;padding:8px 10px 2px}
  img.thumb{width:72px;height:72px}
}
"""


def crumbs(items):
    """items: list of (href or None, label). Last is current."""
    bits = []
    ld_items = []
    for i, (href, label) in enumerate(items, start=1):
        if href:
            bits.append(f'<a href="{href}">{e(label)}</a>')
            ld_items.append({"@type": "ListItem", "position": i, "name": label, "item": BASE + href if href.startswith("/") else href})
        else:
            bits.append(f'<span aria-current="page">{e(label)}</span>')
            ld_items.append({"@type": "ListItem", "position": i, "name": label})
        if i != len(items):
            bits.append('<span class="sep"> / </span>')
    html_bits = f'<nav class="crumbs" aria-label="Breadcrumb">{"".join(bits)}</nav>'
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": ld_items}
    return html_bits, ld


def page(path, title, desc, body, jsonld=None, index=True, crumbs_html="", lastmod=None, canonical=None, og_image=None):
    title = re.sub(r"\s+", " ", title).strip()
    desc = re.sub(r"\s+", " ", desc).strip()
    if len(title) > 60:
        raise SystemExit(f"title too long ({len(title)}) for {path}: {title}")
    if index and not (50 <= len(desc) <= 160):
        raise SystemExit(f"meta length {len(desc)} for {path}: {desc}")
    url = abs_url(path.replace("/index.html", "").replace("index.html", ""))
    if path == "index.html":
        url = abs_url("")
    canon = canonical or url
    canonical_html = "" if canonical is False else f'<link rel="canonical" href="{e(canon)}">'
    ld = "".join(
        f'<script type="application/ld+json">{json.dumps(block, ensure_ascii=False)}</script>'
        for block in (jsonld or [])
    )
    robots = "" if index else '<meta name="robots" content="noindex">'
    og_image_html = ""
    if og_image:
        # Existing hosted site image only, so social previews never point at
        # a remote merchant URL or a file the build does not ship.
        if not os.path.isfile(os.path.join(ROOT, og_image)):
            raise SystemExit(f"og:image file does not exist for {path}: {og_image}")
        og_image_html = f'<meta property="og:image" content="{e(BASE + PREFIX + "/" + og_image)}">'
    nav = (
        f'<a href="{site_href("")}">Deals</a>'
        f'<a href="{site_href("carry-on")}">Carry-ons</a>'
        f'<a href="{site_href("checked")}">Checked</a>'
        f'<a href="{site_href("underseat")}">Underseat</a>'
        f'<a href="{site_href("best")}">Best of</a>'
        f'<a href="{site_href("gifts")}">Gifts</a>'
        f'<a href="{site_href("brands")}">Brands</a>'
    )
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="fo-verify" content="24c27389-b0a3-402f-b1e1-7e6cd9777fe9" />
{robots}<title>{e(title)}</title><meta name="description" content="{e(desc)}">{canonical_html}
<meta property="og:type" content="website"><meta property="og:site_name" content="{e(NAME)}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(url)}">{og_image_html}<meta name="twitter:card" content="summary">
<link rel="icon" type="image/svg+xml" href="{PREFIX}/favicon.svg">
<link rel="alternate" type="application/rss+xml" title="{e(NAME)}" href="{e(abs_url('feed.xml').rstrip('/') if False else BASE+PREFIX+'/feed.xml')}">
<style>{CSS}</style>{ld}</head><body>
<header><a class="logo" href="{site_href("")}">{LOGO_SVG}Luggage<span>Deals</span>Daily</a><input class="nav-toggle" id="nav-toggle" type="checkbox"><label class="nav-burger" for="nav-toggle" aria-label="Menu"><span></span><span></span><span></span></label><nav>{nav}</nav></header>
<main>{crumbs_html}{body}</main>
<footer>
<p>If a page contains a paid link, that page says so above its first product button. <a href="{site_href("disclosure")}">Affiliate disclosure</a>.</p>
<p>Prices and measurements are copied from the maker's public product page on the date shown. We do not publish a price, rating, or measurement we did not read there.</p>
<p>© {CHECKED[:4]} {e(NAME)} · {e(OWNER)} · <a href="{site_href("about")}">About</a> · <a href="{site_href("privacy")}">Privacy</a> · <a href="{site_href("disclosure")}">Disclosure</a> · <a href="{PREFIX}/llms.txt">llms.txt</a> · <a href="{PREFIX}/sitemap.xml">sitemap</a></p>
</footer></body></html>"""
    rel = path if path.endswith(".html") else path.strip("/") + "/index.html"
    if rel == "/index.html":
        rel = "index.html"
    fp = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8") as handle:
        handle.write(doc)
    if index:
        loc = url if path != "index.html" else abs_url("")
        PAGES.append(loc)
        if lastmod:
            PAGE_LASTMOD[loc] = lastmod
        return loc
    return None


def spec_rows(product):
    rows = []
    if product.get("variant"):
        rows.append(("Size priced", product["variant"]))
    if product.get("shell"):
        rows.append(("Shell", product["shell"]))
    if product.get("overall"):
        label = "Overall size"
        if product.get("overall_includes"):
            label += f" ({product['overall_includes']})"
        rows.append((label, product["overall"]))
    if product.get("case_size"):
        rows.append(("Case size", product["case_size"]))
    if product.get("weight"):
        rows.append(("Weight", product["weight"]))
    if product.get("volume"):
        rows.append(("Volume", product["volume"]))
    if product.get("expansion"):
        rows.append(("Expansion listed", product["expansion"]))
    if product.get("material"):
        rows.append(("Material listed", product["material"]))
    if not rows:
        return ""
    body = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in rows)
    return (
        "<div class='box'><h2 style='margin-top:0'>Manufacturer specifications</h2>"
        "<p class='meta'>Copied from that model's public product page. Empty rows are measurements the page did not list.</p>"
        f"<table><tbody>{body}</tbody></table></div>"
    )


LEVEL8_CARRY_ON_IDS = (
    "level8-voyageur-carry-on-20",
    "level8-luminous-carry-on-20",
    "level8-hegent-carry-on-20",
)
LEVEL8_DECISION_IDS = LEVEL8_CARRY_ON_IDS + (
    "level8-voyageur-checked-28",
    "level8-luminous-checked-24",
)


def _spec_numbers(text):
    return [float(value) for value in re.findall(r"\d+(?:\.\d+)?", text or "")]


def level8_metrics(product):
    """Our arithmetic from the catalog's maker specs and fresh listed price."""
    dimensions = _spec_numbers(product.get("overall"))
    weights = _spec_numbers(product.get("weight"))
    volumes = _spec_numbers(product.get("volume"))
    if len(dimensions) != 3 or not weights or not volumes:
        return None
    price = resolved_price(product)
    return {
        "dimensions": sorted(dimensions, reverse=True),
        "linear": round(sum(dimensions), 1),
        "weight": weights[0],
        "volume": volumes[0],
        "price": price,
        "price_per_litre": price / volumes[0] if price is not None else None,
    }


def _price_per_litre(metrics):
    if metrics["price_per_litre"] is None:
        return "not shown without a fresh price"
    return f"${metrics['price_per_litre']:.2f} per stated litre"


def _box_comparison(metrics):
    phrases = []
    for label, value, limit in zip(
        ("height", "width", "depth"), metrics["dimensions"], (22, 14, 9)
    ):
        difference = round(value - limit, 1)
        if difference > 0:
            phrases.append(f"{difference:.1f} in over the {limit:g} in {label}")
        elif difference < 0:
            phrases.append(f"{abs(difference):.1f} in under the {limit:g} in {label}")
        else:
            phrases.append(f"exactly at the {limit:g} in {label}")
    return ", ".join(phrases)


def _strict_box_result(product, metrics):
    if product["category"] != "carry-on":
        return "Checked bag; no airline fit verdict"
    misses = []
    for label, value, limit in zip(
        ("height", "width", "depth"), metrics["dimensions"], (22, 14, 9)
    ):
        difference = round(value - limit, 1)
        if difference > 0:
            misses.append(f"{difference:.1f} in over {label}")
    if not misses:
        return "Strictly fits 22 x 14 x 9 in on maker dimensions"
    return "Misses 22 x 14 x 9 in: " + ", ".join(misses)


def _level8_tradeoff(product, metrics):
    alternatives = {
        "level8-voyageur-carry-on-20": "level8-luminous-carry-on-20",
        "level8-luminous-carry-on-20": "level8-voyageur-carry-on-20",
        "level8-hegent-carry-on-20": "level8-luminous-carry-on-20",
        "level8-voyageur-checked-28": "level8-luminous-checked-24",
        "level8-luminous-checked-24": "level8-voyageur-checked-28",
    }
    alternative = BY_ID[alternatives[product["id"]]]
    other = level8_metrics(alternative)
    link = (
        f"<a href='{site_href('luggage/' + alternative['id'])}'>"
        f"{e(display_name(alternative))}</a>"
    )
    differences = [
        f"{abs(metrics['volume'] - other['volume']):g} L "
        + ("more" if metrics["volume"] > other["volume"] else "less")
        + " stated volume",
        f"{abs(metrics['weight'] - other['weight']):.1f} lb "
        + ("heavier" if metrics["weight"] > other["weight"] else "lighter")
        + " empty",
        f"{abs(metrics['linear'] - other['linear']):.1f} "
        + ("more" if metrics["linear"] > other["linear"] else "fewer")
        + " linear inches",
    ]
    if metrics["price"] is not None and other["price"] is not None:
        differences.append(
            f"${abs(metrics['price'] - other['price']):.2f} "
            + ("more" if metrics["price"] > other["price"] else "less")
            + " at the listed prices"
        )
    notes = ""
    if product["id"] in LEVEL8_CARRY_ON_IDS:
        carry_metrics = [level8_metrics(BY_ID[pid]) for pid in LEVEL8_CARRY_ON_IDS]
        # A missing or stale price resolves to None. Skip the cheapest
        # claim unless every compared bag has a fresh price; never compare
        # or rank None values, and never call a bag cheapest on partial data.
        carry_prices = [row["price"] for row in carry_metrics if row is not None]
        all_priced = len(carry_prices) == len(carry_metrics) and all(
            price is not None for price in carry_prices
        )
        if all(row is not None for row in carry_metrics) and product["id"] == "level8-luminous-carry-on-20" and metrics["weight"] == min(
            row["weight"] for row in carry_metrics
        ) and all_priced and metrics["price"] == min(carry_prices):
            notes = (
                " It is the lightest and cheapest of the three LEVEL8 "
                "carry-ons compared here."
            )
        elif all(row is not None for row in carry_metrics) and product["id"] == "level8-hegent-carry-on-20" and metrics["weight"] == max(
            row["weight"] for row in carry_metrics
        ) and metrics["volume"] == min(row["volume"] for row in carry_metrics):
            notes = (
                " It is the heaviest and has the smallest stated volume of "
                "the three LEVEL8 carry-ons compared here, so skip it on "
                "specs if empty weight or capacity is your priority."
            )
    return (
        f"<p>Compared with the {link}, this bag has "
        + ", ".join(differences)
        + f".{notes}</p>"
    )


def level8_decision_block(product):
    if product["id"] not in LEVEL8_DECISION_IDS:
        return ""
    metrics = level8_metrics(product)
    if metrics is None:
        return ""
    qualifier = (
        f", including {product['overall_includes']}"
        if product.get("overall_includes") else ""
    )
    intro = (
        "<div class='box'><h2 style='margin-top:0'>What the maker specs mean</h2>"
        f"<p>LEVEL8 lists {e(product['overall'])}{e(qualifier)}, "
        f"{e(product['weight'])} empty, and {e(product['volume'])}. Our math "
        f"from those maker dimensions, not measurements by us, is "
        f"<b>{metrics['linear']:.1f} linear inches</b> and "
        f"<b>{_price_per_litre(metrics)}</b>.</p>"
    )
    if product["category"] == "carry-on":
        larger_fits = all(
            value <= limit
            for value, limit in zip(metrics["dimensions"], (24, 16, 10))
        )
        delta_difference = round(metrics["linear"] - 45, 1)
        analysis = (
            "<p>Delta, American, United, JetBlue, and Alaska published a "
            "22 x 14 x 9 in carry-on box on the official pages we rechecked "
            f"on December 15, 2026. This bag is {_box_comparison(metrics)}, "
            f"so it does not strictly fit that box. It is also "
            f"{delta_difference:.1f} linear inches over Delta's 45 linear "
            "inch cap.</p>"
            + (
                "<p>It fits Southwest and Frontier's stated 24 x 16 x 10 in "
                "box on maker dimensions; Frontier's 35 lb packed-weight "
                "limit still applies. "
                if larger_fits
                else "<p>It also misses Southwest and Frontier's stated "
                "24 x 16 x 10 in box on maker dimensions. "
            )
            + "Dimension order, a physical sizer, aircraft, fare, and real "
            "enforcement can change the outcome, so this is planning math, "
            "not a promise at the gate.</p>"
            f"<p>See the <a href='{site_href('guides/carry-on-size-rules')}'>"
            "carry-on size rules by airline</a>"
            + (
                f" and our <a href='{site_href('vs/level8-voyageur-vs-away')}'>"
                "LEVEL8 Voyageur vs Away comparison</a>"
                if product["id"] == "level8-voyageur-carry-on-20"
                else ""
            )
            + ".</p>"
        )
    else:
        # Official airline pages rechecked December 15, 2026: Delta,
        # American, United, JetBlue, Alaska, Southwest, and Frontier all
        # publish a 62-linear-inch standard/oversize threshold. The usual
        # standard weight before overweight charges is 50 lb, except
        # Frontier at 40 lb; premium, status, and route exceptions exist.
        # Spirit ceased operations May 2, 2026, so it is not listed.
        under = round(62 - metrics["linear"], 1)
        size_result = (
            f"{under:.1f} linear inches under"
            if under > 0 else f"{abs(under):.1f} linear inches over"
        )
        qualifier_note = (
            ""
            if product.get("overall_includes")
            else " LEVEL8 did not state whether its dimensions include "
            "the handle and wheels, so measure the packed bag before relying "
            "on that margin."
        )
        analysis = (
            "<p>Delta, American, United, JetBlue, Alaska, Southwest, and "
            "Frontier published a 62 linear inch standard checked-bag size "
            "or oversize threshold on the official pages we rechecked on "
            f"December 15, 2026. On maker dimensions this bag is {size_result} "
            "62 linear inches."
            + qualifier_note
            + "</p>"
            f"<p>Its {metrics['weight']:.1f} lb empty weight leaves "
            f"{50 - metrics['weight']:.1f} lb of contents before the usual "
            "50 lb standard limit on Delta, American, United Economy, "
            "JetBlue, Alaska, and Southwest, and "
            f"{40 - metrics['weight']:.1f} lb before Frontier's 40 lb "
            "checked limit. Premium cabins, status, fares, routes, and "
            "embargoes can change allowances and fees. Check your airline "
            "before you buy or pack it.</p>"
        )
    spec_checked = product.get("checked")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(spec_checked or "")):
        # Midday UTC keeps a date-only catalog stamp on that date in Eastern.
        spec_checked += "T12:00:00Z"
    dates = (
        f"<p class='meta'>Maker specs checked "
        f"{checked_label({'checked': spec_checked})}; price checked "
        f"{checked_label(product)}. We have not hands-on tested this suitcase.</p>"
    )
    return intro + analysis + _level8_tradeoff(product, metrics) + dates + "</div>"


def level8_brand_table():
    rows = ""
    for product_id in LEVEL8_DECISION_IDS:
        product = BY_ID[product_id]
        metrics = level8_metrics(product)
        if metrics is None:
            continue
        shown = money(product) or "Check today's price"
        rows += (
            f"<tr><td data-label='Suitcase'><a href='{site_href('luggage/' + product_id)}'>"
            f"{e(display_name(product))}</a></td>"
            f"<td data-label='Listed price'><b>{e(shown)}</b>"
            f"<div class='meta'>{checked_label(product)}</div>{stock_flag(product)}</td>"
            f"<td data-label='Maker size'>{e(product['overall'])}</td>"
            f"<td data-label='Linear inches'>{metrics['linear']:.1f}</td>"
            f"<td data-label='Weight'>{e(product['weight'])}</td>"
            f"<td data-label='Volume'>{e(product['volume'])}</td>"
            f"<td data-label='Price per litre'>{_price_per_litre(metrics)}</td>"
            f"<td data-label='Strict-box result'>{_strict_box_result(product, metrics)}</td></tr>"
        )
    return (
        "<div class='box'><h2 style='margin-top:0'>Five LEVEL8 suitcases compared</h2>"
        "<p>Our linear-inch and price-per-stated-litre math from LEVEL8's maker "
        "dimensions, not measurements or hands-on testing by us. Carry-on "
        "results use the 22 x 14 x 9 in box Delta, American, United, JetBlue, "
        "and Alaska published on official pages rechecked December 15, 2026. "
        "A sizer and real enforcement can differ. Checked bags get no airline "
        "fit verdict here. The Road Runner and packing cubes stay out of this "
        "paid-suitcase table and their buttons below are plain links.</p>"
        "<table class='stack'><thead><tr><th>Suitcase</th><th>Listed price</th>"
        "<th>Maker size</th><th>Linear inches</th><th>Weight</th><th>Volume</th>"
        "<th>Price per litre</th><th>Strict-box result</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def product_description(product):
    name = display_name(product)
    bits = [f"{name} product page on {merchant_name(product)}."]
    shown = money(product)
    if shown:
        bits.append(f"Listed price {shown} on {checked_label(product)}.")
    if product.get("overall"):
        bits.append(f"Overall size listed as {product['overall']}.")
    if product.get("weight"):
        bits.append(f"Weight listed as {product['weight']}.")
    return " ".join(bits)



def faq_ld(pairs):
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in pairs
        ],
    }


def faq_html(pairs):
    blocks = "".join(f"<h3>{e(q)}</h3><p>{e(a)}</p>" for q, a in pairs)
    return f"<div class='box'><h2 style='margin-top:0'>Questions</h2>{blocks}</div>"


def lead(product):
    shown = money(product)
    when = checked_label(product)
    seller = merchant_name(product)
    if shown:
        was = compare_text(product)
        was_html = f"<span class='was'>{e(was)}</span>" if was else ""
        pct = pct_off(product)
        badge = f"<span class='badge'>{pct}% under compare-at</span>" if pct else ""
        price_html = f"<p class='lead-price'><span class='price'>{e(shown)}</span>{was_html}{badge}</p>"
        source = f"Prices checked {when} on the {seller} product page"
        if was:
            source += ". The crossed-out figure is the compare-at price on that same page."
        if resolved_currency(product) == "EUR":
            source += " Horizn Studios' public cart currency is euros. This is not a dollar price."
    else:
        price_html = "<p class='lead-price'><span class='price'>Check today's price</span></p>"
        source = f"No verified price on file · last look {when}"
    variant = f"<p class='meta'>Price is for the {e(product['variant'])} option.</p>" if product.get("variant") and shown else ""
    btn = ext_a(product, "cta", button_label(product))
    if not btn and not shown:
        btn = "<p class='meta'>This page has no outbound button because we do not have a verified product URL.</p>"
    return (
        f"<div class='lead-offer'><p class='meta'>{e(source)}</p>"
        f"<p class='lead-name'><b>{e(display_name(product))}</b></p>"
        f"{price_html}{variant}{btn}</div>"
    )


def jpeg_size(path):
    """Width and height from a JPEG SOF marker. The site build does not import Pillow."""
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise SystemExit(f"{path} is not a jpeg")
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            if marker == 0xD9:
                break
            i += 2
            continue
        if i + 4 > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2):
            height = int.from_bytes(data[i + 5:i + 7], "big")
            width = int.from_bytes(data[i + 7:i + 9], "big")
            if width > 0 and height > 0:
                return width, height
            break
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if length < 2:
            break
        i += 2 + length
    raise SystemExit(f"{path}: no jpeg size")


def hosted_image(product):
    """Photo saved from the merchant product page. A remote URL is never emitted."""
    filename = product["id"] + ".jpg"
    disk = os.path.join(ROOT, "media", "products", filename)
    if not os.path.isfile(disk):
        return None
    width, height = jpeg_size(disk)
    href = f"{PREFIX}/media/products/{filename}" if PREFIX else f"/media/products/{filename}"
    return href, width, height


def product_img(product, eager=False):
    hosted = hosted_image(product)
    if not hosted:
        return ""
    src, width, height = hosted
    alt = display_name(product)
    extra = "fetchpriority='high'" if eager else "loading='lazy'"
    return (
        f"<img {extra} decoding='async' src='{e(src)}' alt='{e(alt)}' width='{width}' height='{height}'>"
    )


def thumb_img(product):
    """Small copy of the hosted product photo for a table cell."""
    hosted = hosted_image(product)
    if not hosted:
        return ""
    src, _, _ = hosted
    return (
        f"<img class='thumb' loading='lazy' decoding='async' src='{e(src)}' alt='{e(display_name(product))}' "
        f"width='72' height='72'>"
    )


def thumb_cell(product, label="Photo"):
    return f"<td class='thumb' data-label='{e(label)}'>{thumb_img(product)}</td>"


def listed(product):
    """A deal we can show: it has the merchant's own product page."""
    return plain_product_url(product) is not None


def photo(product):
    img = product_img(product, eager=True)
    if not img:
        return "<p class='meta'>No manufacturer photo is stored for this page.</p>"
    return (
        f"<figure class='hero-photo'>{img}"
        f"<figcaption class='meta'>Photo from the {e(merchant_name(product))} product page.</figcaption></figure>"
    )


def card(product, placement="grid"):
    shown = money(product)
    price = f"<div class='price' style='font-size:22px'>{e(shown)}</div>" if shown else "<div class='meta'>Check today's price</div>"
    was = compare_text(product)
    was_html = f"<div class='meta'>Compare-at {e(was)}</div>" if was else ""
    if product.get("variant") and shown:
        was_html += f"<div class='meta'>Price is for the {e(product['variant'])} option.</div>"
    img = product_img(product)
    internal = site_href(f"luggage/{product['id']}")
    return (
        f"<article class='card'>{img}"
        f"<div class='brand'>{e(product['brand'])}</div>"
        f"<div class='nm'><a href='{internal}'>{e(display_name(product))}</a></div>"
        f"{price}{was_html}"
        f"{ext_a(product, placement, button_label(product))}</article>"
    )


def related_products(product):
    family = [p for p in PRODUCTS if p["family"] == product["family"] and p["id"] != product["id"] and p.get("url")]
    category = [
        p for p in PRODUCTS
        if p["category"] == product["category"] and p["family"] != product["family"] and p.get("url") and resolved_price(p) is not None
    ]
    return family[:4], category[:4]


def related_sections(product):
    family, category = related_products(product)
    html_bits = ""
    if family:
        html_bits += "<h2>Other sizes and models in this line</h2><div class='grid'>" + "".join(card(p, "also") for p in family) + "</div>"
    if category:
        html_bits += "<h2>More in this category</h2><div class='grid'>" + "".join(card(p, "also") for p in category) + "</div>"
    return html_bits


def product_faqs(product):
    name = display_name(product)
    seller = merchant_name(product)
    shown = money(product)
    when = checked_label(product)
    if shown:
        q1 = (
            f"What price is listed for the {name}?",
            f"On {when}, the {seller} product page listed {shown}"
            + (f" for the {product['variant']} option." if product.get("variant") else ".")
            + (" The compare-at price on that page was " + compare_text(product) + "." if compare_text(product) else ""),
        )
    else:
        q1 = (
            f"What does the {name} cost?",
            "We do not have a price copied from a current product page, so this page does not show a number.",
        )
    if product.get("in_stock") is False:
        q_link = (
            "Is it in stock?",
            f"No. The {seller} product page showed it out of stock (sold out) when checked {when}, so this page has no buy button.",
        )
    elif plain_product_url(product):
        merchant = MERCHANTS[product["merchant"]]
        tracked = product["id"] in LEVEL8_AWIN_URLS or (
            product.get("role") == "affiliate" and bool(
                merchant.get("awin_click_url") or merchant.get("cj_click_url")
            )
        )
        if tracked:
            q_link = (
                "Where does the button go?",
                f"It opens the {seller} product page in a new tab. The link is an affiliate link.",
            )
        else:
            q_link = (
                "Where does the button go?",
                f"It opens the {seller} product page in a new tab.",
            )
    else:
        q_link = (
            "Where can I buy it?",
            "This page has no buy button because we do not have a verified product URL.",
        )
    specs = []
    if product.get("overall"):
        specs.append(f"overall {product['overall']}")
    if product.get("weight"):
        specs.append(f"weight {product['weight']}")
    if product.get("volume"):
        specs.append(f"volume {product['volume']}")
    if specs:
        q_spec = (
            f"What size does {seller} list?",
            "The product page lists " + ", ".join(specs) + ". Measurements that were not on that page are left blank here.",
        )
    else:
        q_spec = (
            f"What size does {seller} list?",
            "The product text we read did not include a measurement we could copy, so this page does not print one.",
        )
    return [q1, q_spec, q_link, (
        "How current is this page?",
        f"Prices checked {when}. They can change. Open the maker's page to see today's figure.",
    )]


def render_product(product):
    use_sid("deal", product["id"])
    name = display_name(product)
    shown = money(product)
    seller = merchant_name(product)
    when = checked_label(product)
    short_name = re.sub(r"\s*\([^)]*\)", "", product["name"]).strip()
    if shown:
        title = next(c for c in (
            f"{name}: {shown}",
            f"{product['brand']} {short_name}: {shown}",
            f"{short_name}: {shown}",
            f"{product['brand']} {shown}",
        ) if len(c) <= 60)
        desc = next(c for c in (
            f"{name} is {shown} at {seller}, checked {when}. Maker measurements are on the page when the product page listed them.",
            f"{product['brand']} {short_name} is {shown} at {seller}, checked {when}.",
            f"{short_name} is {shown} at {seller}, checked {when}.",
        ) if 50 <= len(c) <= 160)
    else:
        title = next(c for c in (
            f"{name}: check today's price",
            f"{product['brand']}: check today's price",
        ) if len(c) <= 60)
        desc = f"No verified price for {name}. Compare priced Travelpro and LEVEL8 bags on this site instead of a guessed number."
        if len(desc) > 160:
            desc = f"No verified price for {product['brand']} {short_name}. Compare priced Travelpro and LEVEL8 bags instead."
    path = f"luggage/{product['id']}"
    if product["category"] in ("carry-on", "checked", "underseat"):
        section_href = site_href(product["category"])
        section_label = {"carry-on": "Carry-ons", "checked": "Checked", "underseat": "Underseat"}[product["category"]]
    elif product["category"] in ("packing-cube", "backpack", "weekender", "duffel"):
        section_href = site_href("accessories")
        section_label = "Accessories"
    else:
        section_href = site_href("brands")
        section_label = "Brands"
    crumb_html, crumb_ld = crumbs([
        (site_href(""), "Deals"),
        (section_href, section_label),
        (None, name),
    ])
    faqs = product_faqs(product)
    family, category = related_products(product)
    disclosure = level8_disclosure(
        [product, *family, *category],
        " We have not hands-on tested this suitcase."
        if product["id"] in LEVEL8_AWIN_URLS else "",
    )
    body = (
        f"<h1>{e(name)}</h1>"
        f"<p class='sub'>{e(product['brand'])} · {e(product['category'].replace('-', ' '))}</p>"
        + disclosure
        + lead(product)
        + photo(product)
        + spec_rows(product)
        + level8_decision_block(product)
        + faq_html(faqs)
        + related_sections(product)
    )
    # We are not the seller and prices are dated snapshots: no Product/Offer schema.
    blocks = [crumb_ld, faq_ld(faqs)]
    page(path, title, desc, body, blocks, index=listed(product), crumbs_html=crumb_html, lastmod=hub_lastmod([product]))
    if shown:
        FEED.append((name, abs_url(path), desc))


def category_page(slug, title, desc, intro, products):
    use_sid("cat", slug)
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (None, title)])
    faqs = [(
        f"Where do these {title.lower()} prices come from?",
        f"Prices checked {checked_label({'checked': CHECKED})}. Each figure was copied from that maker's public product page. Models without a verified price are not given a number.",
    ), (
        "Where does the button go?",
        "It opens the maker's own product page.",
    )]
    body = (
        f"<h1>{e(title)}</h1><p class='sub'>{e(intro)}</p>"
        + level8_disclosure(products)
        + "<div class='grid'>" + "".join(card(p) for p in products) + "</div>"
        + faq_html(faqs)
    )
    page(slug, title, desc, body, [crumb_ld, faq_ld(faqs)], crumbs_html=crumb_html, lastmod=hub_lastmod(products))


def best_page(slug, title, desc, intro, products, extra="", og_image=None):
    use_sid("best", slug)
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (site_href("best"), "Best of"), (None, title)])
    rows = []
    for p in products:
        shown = money(p) or "Check today's price"
        size = p.get("overall") or "—"
        rows.append(
            f"<tr>{thumb_cell(p)}<td data-label='Model'><a href='{site_href('luggage/'+p['id'])}'>{e(display_name(p))}</a>"
            f"<div class='meta'>{e(merchant_name(p))}</div></td>"
            f"<td data-label='Size'>{e(size)}</td><td data-label='Listed'><b>{e(shown)}</b></td>"
            f"<td>{ext_a(p, 'table', button_label(p), cls='')}</td></tr>"
        )
    priced = [p for p in products if resolved_price(p) is not None]
    faqs = [(
        "How is this list ordered?",
        "Dollar prices are listed before euro prices. Within one currency the lower listed price is first. This is a price sort of pages we checked, not a lab test.",
    ), (
        "Why are some famous suitcases missing a price?",
        "Away, Monos, Béis, Calpak, and Briggs & Riley appear when a price was on the brand's own site. Samsonite Freeform and Tumi are left off because this site has no verified product page for them.",
    )]
    if priced:
        low = min(priced, key=lambda p: (0 if resolved_currency(p) == "USD" else 1, resolved_price(p)))
        faqs.insert(0, (
            "Which checked price is the lowest on this page?",
            f"{display_name(low)} at {money(low)} on the {merchant_name(low)} page. Prices checked {checked_label(low)}.",
        ))
    body = (
        f"<h1>{e(title)}</h1><p>{e(intro)}</p>" + level8_disclosure(products) + extra
        + "<table class='stack'><thead><tr><th class='thumb'>Photo</th><th>Model</th><th>Listed size</th><th>Listed price</th><th></th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>"
        + "<h2>Pages</h2><div class='grid'>" + "".join(card(p) for p in products) + "</div>"
        + faq_html(faqs)
    )
    blocks = [crumb_ld, faq_ld(faqs)]
    page(f"best/{slug}", f"{title}", desc, body, blocks, crumbs_html=crumb_html, lastmod=hub_lastmod(products), og_image=og_image)


def vs_page(slug, title, left_id, right_id, intro):
    use_sid("vs", slug)
    a = BY_ID[left_id]
    b = BY_ID[right_id]
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (site_href("best"), "Best of"), (None, title)])
    def cell(p, field):
        if field == "price":
            return money(p) or "No verified price"
        if field == "seller":
            return merchant_name(p)
        return p.get(field) or "Not listed on the page we read"
    rows = ""
    for label, field in (
        ("Listed price", "price"),
        ("Seller", "seller"),
        ("Overall size", "overall"),
        ("Weight", "weight"),
        ("Volume", "volume"),
        ("Shell", "shell"),
        ("Material", "material"),
    ):
        rows += (
            f"<tr><th>{e(label)}</th>"
            f"<td data-label='{e(display_name(a))}'>{e(cell(a, field))}</td>"
            f"<td data-label='{e(display_name(b))}'>{e(cell(b, field))}</td></tr>"
        )
    rows = (
        f"<tr><th>Photo</th><td class='thumb' data-label='{e(display_name(a))}'>{thumb_img(a)}</td>"
        f"<td class='thumb' data-label='{e(display_name(b))}'>{thumb_img(b)}</td></tr>"
        + rows
    )
    rows += (
        f"<tr><th></th><td data-label='{e(display_name(a))}'>{ext_a(a, 'table', button_label(a))}</td>"
        f"<td data-label='{e(display_name(b))}'>{ext_a(b, 'table', button_label(b))}</td></tr>"
    )
    faqs = [(
        f"Which listed price is lower, {display_name(a)} or {display_name(b)}?",
        price_compare_sentence(a, b),
    ), (
        "Where do the buttons go?",
        "Each button opens that brand's own product page.",
    ), (
        "Did you test these bags?",
        "No. The table repeats the price and the measurements printed on each product page. It is not a wear test.",
    )]
    tracked = any(
        links.is_tracking_url(outbound(product, "table")[0] or "")
        for product in (a, b)
    )
    if slug == LEVEL8_VS_AWAY_SLUG:
        disclosure = (
            "<p class='meta'>Disclosure: if you buy through the LEVEL8 links on "
            "this page, we earn a commission from LEVEL8. The Away links are "
            "plain links and do not pay us. This is a spec comparison; we have "
            "not hands-on tested these bags.</p>"
        )
    elif tracked:
        disclosure = (
            "<p class='meta'>Disclosure: some product buttons on this page are "
            "affiliate links, and we may earn a commission if you buy through "
            "one. That does not change the price on the maker's page.</p>"
        )
    else:
        disclosure = (
            "<p class='meta'>Disclosure: the product buttons on this page are "
            "plain links to each maker's own page, and we do not earn a "
            "commission from them.</p>"
        )
    verdict = ""
    if slug == "level8-voyageur-vs-away":
        verdict = (
            "<div class='box'><h2>Which one fits your trip?</h2>"
            f"<p>{e(price_compare_sentence(a, b))}</p>"
            "<p>Choose the LEVEL8 Voyageur if the lower listed price, 2 L more "
            "stated capacity (43 L vs 41 L), and wide handle matter most, and "
            "your airline does not strictly enforce width and depth. Choose "
            "Away The Carry-On if the lighter weight (7.5 lb vs 8.1 lb), "
            "100-day returns on unused items, and dimensions closer to common limits matter more.</p>"
            "<p><strong>Airline fit warning:</strong> on maker dimensions, "
            "neither strictly fits Delta's listed 22 x 14 x 9 in box or 45 "
            "linear inch total. The LEVEL8 is 46.2 linear inches and the Away "
            "is 45.5 linear inches. Choose neither without checking your "
            "airline if strict carry-on compliance is the priority. See our "
            f"<a href='{site_href('guides/carry-on-size-rules')}'>carry-on size rules by airline</a>; "
            "it lists the sourced limits we checked on December 14, 2026.</p>"
            "<p>We did not hands-on test either suitcase. Specs and prices are "
            f"from the maker pages checked {e(checked_label(a))}.</p></div>"
        )
    if slug == "travelpro-platinum-elite-vs-away":
        verdict = (
            "<div class='box'><h2>Which one fits your trip?</h2>"
            f"<p>{e(price_compare_sentence(a, b))}</p>"
            "<p>Choose the Travelpro Platinum Elite if 5 L more stated "
            "capacity (46 L vs 41 L), a softside case, and expansion of up "
            "to 2 inches matter most. Choose Away The Carry-On if the lighter "
            "weight (7.5 lb vs 7.8 lb), hard shell, 100-day returns on unused "
            "items, and dimensions closer to common limits matter more.</p>"
            "<p><strong>Airline fit warning:</strong> on maker dimensions, "
            "neither strictly fits Delta's listed 22 x 14 x 9 in box or 45 "
            "linear inch total. The Travelpro is 47.0 linear inches before "
            "expansion and the Away is 45.5 linear inches. Choose neither "
            "without checking your airline if strict carry-on compliance is "
            "the priority. See our "
            f"<a href='{site_href('guides/carry-on-size-rules')}'>carry-on size rules by airline</a>; "
            "it lists the sourced limits we checked on December 14, 2026.</p>"
            "<p>We did not hands-on test either suitcase. Specs and prices are "
            f"from the maker pages checked {e(checked_label(a))}.</p></div>"
        )
    related = ""
    if slug == "travelpro-platinum-elite-vs-away":
        related = (
            "<p>More comparisons with the same Away bag: see the "
            f"<a href='{site_href('vs/level8-voyageur-vs-away')}'>LEVEL8 Voyageur vs Away The Carry-On comparison</a> "
            "for the LEVEL8 Voyageur's listed price and maker dimensions against Away, or the "
            f"<a href='{site_href('best/away-alternatives')}'>Away The Carry-On alternatives sorted by price</a> "
            "for the other carry-ons we list against it.</p>"
        )
    body = (
        f"<h1>{e(title)}</h1><p>{e(intro)}</p>"
        + disclosure
        + "<div class='box'><table class='stack'><thead><tr><th></th><th>"
        + f"<a href='{site_href('luggage/'+a['id'])}'>{e(display_name(a))}</a></th><th>"
        + f"<a href='{site_href('luggage/'+b['id'])}'>{e(display_name(b))}</a></th></tr></thead><tbody>{rows}</tbody></table></div>"
        + verdict
        + related
        + faq_html(faqs)
        + "<div class='grid'>" + card(a) + card(b) + "</div>"
    )
    # A comparison links to other sellers and is not a single-product
    # merchant listing, so it carries no Product/Offer structured data.
    blocks = [crumb_ld, faq_ld(faqs)]
    meta = intro
    short_names = {
        "travelpro-platinum-elite-vs-away": "Travelpro Platinum Elite",
        "level8-voyageur-vs-away": "LEVEL8 Voyageur",
    }
    if slug in short_names and money(a) and money(b) and a.get("volume") and b.get("volume"):
        checked = max(
            str(a.get("price_checked") or a.get("checked") or ""),
            str(b.get("price_checked") or b.get("checked") or ""),
        )
        meta = (
            f"{short_names[slug]} ({money(a)}, {a['volume']}) vs Away The Carry-On "
            f"({money(b)}, {b['volume']}), checked {checked_label({'checked': checked})}. "
            "Neither strictly fits 22 x 14 x 9 in. Not tested."
        )
    if not (50 <= len(meta) <= 160):
        meta = f"{display_name(a)} vs {display_name(b)}: listed prices and the measurements each product page published, checked {checked_label(a)}."
    if len(meta) > 160:
        meta = f"{display_name(a)} vs {display_name(b)}, with listed prices checked {checked_label(a)}."
    page(f"vs/{slug}", title, meta, body, blocks, crumbs_html=crumb_html, lastmod=hub_lastmod([a, b]))


def price_compare_sentence(a, b):
    pa, pb = resolved_price(a), resolved_price(b)
    if pa is None or pb is None:
        return "One of these pages has no verified price, so this page does not call a winner on price."
    if resolved_currency(a) != resolved_currency(b):
        return f"{display_name(a)} is listed at {money(a)} and {display_name(b)} at {money(b)}. The currencies differ, so they are not ranked against each other."
    if pa == pb:
        return f"Both pages listed {money(a)} on {checked_label(a)}."
    low, high = (a, b) if pa < pb else (b, a)
    difference = abs(pb - pa)
    symbol = "$" if resolved_currency(a) == "USD" else "€"
    return (
        f"{display_name(low)} is {symbol}{difference:,.2f} cheaper at {money(low)}. "
        f"{display_name(high)} is listed at {money(high)}, "
        f"{symbol}{difference:,.2f} more. Prices checked {checked_label(a)}."
    )


def _gift_budget_band(product):
    price = resolved_price(product)
    if price is None:
        return "No fresh price"
    if resolved_currency(product) != "USD":
        return "Euro-priced; not converted"
    if price < 100:
        return "Under $100"
    if price < 200:
        return "$100-$199"
    if price < 300:
        return "$200-$299"
    return "$300 and up"


def _gift_suitability(product):
    return {
        "carry-on": "A wheeled cabin case; compare the maker size with the recipient's airline before buying",
        "underseat": "A smaller second bag; personal-item limits differ by airline",
        "backpack": "Hands-free travel or daily carry, if the listed size works",
        "packing-cube": "A lower-budget add-on for someone who already owns a suitcase",
        "weekender": "Short trips without a wheeled case",
        "duffel": "A larger soft bag when wheels are not wanted",
    }.get(product["category"], "Check the listed size and use before buying")


def gift_criteria_block(picks, criteria):
    rows = ""
    for product in picks:
        specs = []
        if product.get("overall"):
            size = product["overall"]
            if product.get("overall_includes"):
                size += f" ({product['overall_includes']})"
            specs.append(size)
        if product.get("weight"):
            specs.append(product["weight"])
        if product.get("volume"):
            specs.append(product["volume"])
        spec_text = " · ".join(specs) or "Size, weight, and volume not listed in our catalog"
        shown = money(product) or "Check today's price"
        rows += (
            f"<tr><td data-label='Pick'><a href='{site_href('luggage/' + product['id'])}'>"
            f"{e(display_name(product))}</a></td>"
            f"<td data-label='Listed price'><b>{e(shown)}</b>"
            f"<div class='meta'>{checked_label(product)}</div>{stock_flag(product)}</td>"
            f"<td data-label='Budget band'>{e(_gift_budget_band(product))}</td>"
            f"<td data-label='Maker specs'>{e(spec_text)}</td>"
            f"<td data-label='Who it may suit'>{e(_gift_suitability(product))}</td></tr>"
        )
    return (
        "<div class='box'><h2 style='margin-top:0'>How to choose, "
        "December 15, 2026</h2>"
        f"<p>{e(criteria)}</p>"
        "<p>We have not hands-on tested these products and this is not a "
        "best-gift ranking. Prices and maker specs are the catalog figures "
        "copied from each maker's page on the dates shown; shipping, "
        "delivery dates, and returns were not checked here.</p>"
        "<table class='stack'><thead><tr><th>Pick</th><th>Listed price</th>"
        "<th>Budget band</th><th>Maker specs</th><th>Who it may suit</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def gift_page(slug, title, desc, intro, ids, criteria):
    use_sid("gifts", slug)
    picks = [BY_ID[i] for i in ids]
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (site_href("gifts"), "Gifts"), (None, title)])
    faqs = [(
        "Are these ranked as the best gifts?",
        "No. They are products with a price copied from the maker, grouped for this occasion. Each card shows that product's own listed price.",
    ), (
        "Can I buy them from this site?",
        "The button opens the maker's own product page.",
    )]
    body = (
        f"<h1>{e(title)}</h1><p>{e(intro)}</p>"
        + level8_disclosure(picks)
        + gift_criteria_block(picks, criteria)
        + lead(picks[0])
        + "<div class='grid'>" + "".join(card(p) for p in picks) + "</div>"
        + faq_html(faqs)
    )
    page(f"gifts/{slug}", title, desc, body, [crumb_ld, faq_ld(faqs)], crumbs_html=crumb_html, lastmod=hub_lastmod(picks))


def fit_depth_sections():
    # Step 3 fit depth, added December 18, 2026. Every number below comes
    # from the verified prep pack (hidden_files/luggage-step3-fit-prep-
    # 2026-12-18.md): airline limits read on each airline's own official
    # page on December 18, 2026, bag dimensions and prices from
    # data/catalog.json (maker-published, price_checked 2026-12-18).
    # Planning math from published specs only, never hands-on testing.
    # Spirit is excluded (ceased operations May 2026) and CHAMPS is
    # excluded (no catalog entry). Bags with no recorded price or specs
    # (Platinum Elite Compact Hardside price/stock, Away Bigger Carry-On
    # specs) get no verdict here.
    two_boxes = (
        "<div class='box'><h2 style='margin-top:0'>The two boxes, checked December 18, 2026</h2>"
        "<p>The five airlines below publish two different carry-on boxes. Delta, United, and American "
        "publish 22 x 14 x 9 inches; Delta also caps the three dimensions added together at 45 linear "
        "inches. Southwest and Frontier publish a larger 24 x 16 x 10 inch box. We re-read each "
        "airline's own page on December 18, 2026 and print only what we could read there.</p>"
        "<table class='stack'><thead><tr><th>Airline</th><th>Carry-on max</th><th>Weight and personal item</th><th>Source</th></tr></thead><tbody>"
        "<tr><th>Delta</th><td data-label='Carry-on max'>22 x 14 x 9 in per axis, and 45 linear in combined</td>"
        "<td data-label='Weight and personal item'>No carry-on weight stated on the page read. No personal-item size published; the item must fit under the seat in front.</td>"
        "<td data-label='Source'><a rel='noopener' target='_blank' href='https://www.delta.com/us/en/baggage/carry-on-baggage'>Delta official page</a><br>Checked December 18, 2026</td></tr>"
        "<tr><th>United</th><td data-label='Carry-on max'>22 x 14 x 9 in, handle and wheels included</td>"
        "<td data-label='Weight and personal item'>No carry-on weight stated on the page read. Personal item 17 x 10 x 9 in, under the seat.</td>"
        "<td data-label='Source'><a rel='noopener' target='_blank' href='https://www.united.com/en/us/fly/baggage.html'>United official page</a><br>Checked December 18, 2026</td></tr>"
        "<tr><th>American</th><td data-label='Carry-on max'>22 x 14 x 9 in, handles and wheels included; must fit the airport sizer</td>"
        "<td data-label='Weight and personal item'>No carry-on weight stated on the page read. Personal item 18 x 14 x 8 in, under the seat in front.</td>"
        "<td data-label='Source'><a rel='noopener' target='_blank' href='https://www.aa.com/web/i18n/travel-info/baggage/carry-on-baggage.html'>American official page</a><br>Checked December 18, 2026</td></tr>"
        "<tr><th>Southwest</th><td data-label='Carry-on max'>24 x 16 x 10 in; wheels, handles, and attachments count</td>"
        "<td data-label='Weight and personal item'>No carry-on weight stated on the page read. No personal-item size published; the item goes under the seat.</td>"
        "<td data-label='Source'><a rel='noopener' target='_blank' href='https://www.southwest.com/html/customer-service/travel-fees.html'>Southwest official page</a><br>Checked December 18, 2026</td></tr>"
        "<tr><th>Frontier</th><td data-label='Carry-on max'>24 x 16 x 10 in, handles, wheels, and straps included; size checked during boarding</td>"
        "<td data-label='Weight and personal item'>35 lb maximum carry-on weight. Personal item 18 x 14 x 8 in. A carry-on is a paid extra on Frontier; the personal item is what the fare includes.</td>"
        "<td data-label='Source'><a rel='noopener' target='_blank' href='https://www.flyfrontier.com/1420'>Frontier official page</a><br>Checked December 18, 2026</td></tr>"
        "</tbody></table>"
        "<p>No weight limit stated on a page is not the same as no weight limit existing; we print only "
        "what the page said on the date shown. We also do not state fare-by-fare allowances here.</p></div>"
    )
    # (bag, maker size H x W x D, linear, listed price, Delta result,
    #  United and American result, Southwest and Frontier result)
    matrix = [
        ("LEVEL8 Voyageur Carry-On 20", "21.3 x 15.1 x 9.8 in", "46.2", "$259.99", "Over: width +1.1 in, depth +0.8 in; 46.2 linear in is also over the 45 cap", "Over: width +1.1 in, depth +0.8 in", "At or under on every axis"),
        ("LEVEL8 Luminous Carry-On 20", "21.5 x 14.5 x 9.2 in", "45.2", "$169.99", "Over: width +0.5 in, depth +0.2 in; 45.2 linear in is also over the 45 cap", "Over: width +0.5 in, depth +0.2 in", "At or under on every axis"),
        ("LEVEL8 Hegent Carry-On 20", "22.0 x 15.0 x 9.0 in", "46.0", "$239.99", "Over: width +1.0 in; 46.0 linear in is also over the 45 cap", "Over: width +1.0 in", "At or under on every axis"),
        ("LEVEL8 Road Runner Carry-On 20", "21.7 x 14.5 x 9.6 in", "45.8", "$189.99", "Over: width +0.5 in, depth +0.6 in; 45.8 linear in is also over the 45 cap", "Over: width +0.5 in, depth +0.6 in", "At or under on every axis"),
        ("Travelpro Platinum Elite Carry-On Spinner", "23.5 x 14.5 x 9.0 in", "47.0", "$365.00", "Over: height +1.5 in, width +0.5 in; 47.0 linear in is also over the 45 cap", "Over: height +1.5 in, width +0.5 in", "At or under on every axis"),
        ("Travelpro Platinum Elite Carry-On Rollaboard", "23.0 x 14.5 x 9.0 in", "46.5", "$365.00", "Over: height +1.0 in, width +0.5 in; 46.5 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in", "At or under on every axis"),
        ("Travelpro Platinum Elite International Carry-On Spinner", "21.75 x 15.75 x 7.75 in", "45.25", "$365.00", "Over: width +1.75 in; 45.25 linear in is also over the 45 cap", "Over: width +1.75 in", "At or under on every axis"),
        ("Travelpro Platinum Elite Carry-On Hardside Spinner", "23.0 x 14.5 x 9.5 in", "47.0", "$345.00", "Over: height +1.0 in, width +0.5 in, depth +0.5 in; 47.0 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in, depth +0.5 in", "At or under on every axis"),
        ("Travelpro Maxlite 5 Carry-On Spinner", "23.0 x 14.5 x 9.0 in", "46.5", "$148.00", "Over: height +1.0 in, width +0.5 in; 46.5 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in", "At or under on every axis"),
        ("Travelpro Maxlite 5 Carry-On Rollaboard", "23.0 x 14.5 x 9.0 in", "46.5", "$138.00", "Over: height +1.0 in, width +0.5 in; 46.5 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in", "At or under on every axis"),
        ("Travelpro Maxlite 5 Compact Carry-On Spinner", "22.0 x 14.0 x 9.0 in", "45.0", "$138.00", "At or under on every axis; 45.0 linear in is exactly at the 45 cap", "At or under on every axis", "At or under on every axis"),
        ("Travelpro Maxlite 5 International Carry-On Spinner", "21.75 x 15.75 x 7.75 in", "45.25", "$148.00", "Over: width +1.75 in; 45.25 linear in is also over the 45 cap", "Over: width +1.75 in", "At or under on every axis"),
        ("Travelpro Crew Classic Carry-On Spinner", "23.0 x 14.5 x 9.5 in", "47.0", "$238.00", "Over: height +1.0 in, width +0.5 in, depth +0.5 in; 47.0 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in, depth +0.5 in", "At or under on every axis"),
        ("Travelpro Crew Classic Compact Carry-On Spinner", "22.0 x 14.0 x 9.0 in", "45.0", "$238.00", "At or under on every axis; 45.0 linear in is exactly at the 45 cap", "At or under on every axis", "At or under on every axis"),
        ("Travelpro Crew Classic Carry-On Rollaboard", "23.0 x 14.5 x 9.5 in", "47.0", "$228.00", "Over: height +1.0 in, width +0.5 in, depth +0.5 in; 47.0 linear in is also over the 45 cap", "Over: height +1.0 in, width +0.5 in, depth +0.5 in", "At or under on every axis"),
        ("Away The Carry-On", "22.0 x 14.4 x 9.1 in", "45.5", "$275.00", "Over: width +0.4 in, depth +0.1 in; 45.5 linear in is also over the 45 cap", "Over: width +0.4 in, depth +0.1 in", "At or under on every axis"),
    ]
    rows = ""
    for name, size, linear, price, delta, ua, swf in matrix:
        rows += (
            f"<tr><th>{e(name)}</th>"
            f"<td data-label='Maker size'>{e(size)}<br>{e(linear)} linear in</td>"
            f"<td data-label='Listed price'>{e(price)}<div class='meta'>Checked December 18, 2026</div></td>"
            f"<td data-label='Delta'>{e(delta)}</td>"
            f"<td data-label='United and American'>{e(ua)}</td>"
            f"<td data-label='Southwest and Frontier'>{e(swf)}</td></tr>"
        )
    catalog_matrix = (
        "<div class='box'><h2 style='margin-top:0'>Our catalog against each box</h2>"
        "<p>This is planning math from published specs, not hands-on testing. We did not measure any "
        "bag or put one in a sizer. Each bag's maker-published overall size, wheels and handles "
        "included where the maker states it, is compared axis by axis with the airline's published "
        "limit above. A bag counts as at or under only when every published dimension is at or under "
        "the limit on every axis, and, for Delta, the linear total is also at or under 45 inches. "
        "Any axis over is printed as over, with the amount. Airlines measure with wheels and handles "
        "and their staff decide on the day, so an at-or-under row here is not a promise about any "
        "sizer or gate. Sizes are the maker's unexpanded figures where a bag expands; an expanded "
        "bag is larger, not smaller. Prices were checked on December 18, 2026.</p>"
        "<table class='stack'><thead><tr><th>Bag</th><th>Maker size</th><th>Listed price</th>"
        "<th>Delta 22 x 14 x 9 in + 45 linear in</th><th>United and American 22 x 14 x 9 in</th>"
        "<th>Southwest and Frontier 24 x 16 x 10 in</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        "<p>Read the table as two different answers for the same bags. On published dimensions, every "
        "in-stock carry-on in this table is at or under Southwest and Frontier's larger box, including "
        "the LEVEL8 carry-ons and Away The Carry-On, which are over the 22 x 14 x 9 inch box on width "
        "and, for most, depth. The LEVEL8 Luminous is the closest miss on the smaller box, 0.5 in over "
        "on width and 0.2 in over on depth; close is still over, and we do not round it up. Frontier's "
        "35 lb packed-weight limit also applies, and a carry-on is a paid extra on Frontier.</p>"
        f"<p>The full spec tables behind two of these rows are in our <a href='{site_href('vs/level8-voyageur-vs-away')}'>LEVEL8 Voyageur vs Away The Carry-On, full spec table</a> "
        f"and <a href='{site_href('vs/travelpro-platinum-elite-vs-away')}'>Travelpro Platinum Elite vs Away The Carry-On, full spec table</a>. "
        f"All of the LEVEL8 rows are collected on our <a href='{site_href('brands/level8')}'>LEVEL8 brand page, with maker sizes and listed prices</a>.</p></div>"
    )
    three_exact = (
        "<div class='box'><h2 style='margin-top:0'>The three that measure exactly 22 x 14 x 9</h2>"
        "<p>Of the carry-ons in our catalog with published dimensions, three are listed by their maker "
        "at exactly 22 x 14 x 9 inches, the published maximum for Delta, United, and American: the "
        "Travelpro Maxlite 5 Compact Carry-On Spinner at $138.00, the Travelpro Crew Classic Compact "
        "Carry-On Spinner at $238.00, and the Travelpro Platinum Elite Compact Carry-On Hardside "
        "Spinner, prices checked December 18, 2026. Exactly at the maximum means zero slack: the "
        "maker lists the bag at the limit, which is not the same as a promise about any airport "
        "sizer.</p>"
        "<p>Our catalog does not record a price or stock status for the Platinum Elite Compact "
        "Hardside Spinner, so this page shows no price for it; check today's price on the maker's "
        "page before relying on it. The other two are priced above. The Maxlite 5 Compact also "
        f"appears in our <a href='{site_href('best/best-luggage-under-200')}'>Travelpro Maxlite 5 Compact at $138 in the under-$200 sort</a>.</p></div>"
    )
    checked_bags = (
        "<div class='box'><h2 style='margin-top:0'>Checked bags are not carry-ons</h2>"
        "<p>The two LEVEL8 checked bags in our catalog are over every carry-on box above and are not "
        "carry-ons. The only checked-bag limit we verified on an airline's own page in this pass is "
        "Frontier's: 62 linear inches and 40 lb, read on Frontier's official page on December 18, "
        "2026. Against that Frontier limit only, the LEVEL8 Luminous Checked 24 (26.0 x 17.5 x 10.4 "
        "in, 53.9 linear in, $209.99, checked December 18, 2026) is 8.1 linear inches under on size, "
        "and the LEVEL8 Voyageur Checked 28 (29.1 x 16.6 x 13.3 in, 59.0 linear in, $329.99, checked "
        "December 18, 2026) is 3.0 linear inches under. Their empty weights, 9.8 lb and 12.4 lb, are "
        "under 40 lb; the packed weight is the traveler's, and a packed bag can go over. We have not "
        "read the checked-bag pages of Delta, United, American, or Southwest in this pass, so this "
        "page makes no checked-bag statement for those four airlines.</p></div>"
    )
    personal_items = (
        "<div class='box'><h2 style='margin-top:0'>Personal items: even bags named underseat can measure over</h2>"
        "<p>United publishes a personal-item size of 17 x 10 x 9 inches; American and Frontier "
        "publish 18 x 14 x 8 inches. Delta and Southwest publish no personal-item size, so no "
        "comparison is possible for them and this page prints none. Against the published sizes, "
        "checked December 18, 2026, two products with underseat in the name measure over most of "
        "them on maker dimensions: the Travelpro Maxlite 5 Rolling Underseat ($128.00, 17.5 x 14.5 x "
        "8.5 in) is over on all three, and the Travelpro Crew Classic Rolling UnderSeat ($198.00, "
        "17.0 x 14.0 x 8.75 in) is over on all three. The Travelpro Platinum Elite UnderSeat Tote "
        "($185.00, 16.5 x 10.25 x 7.5 in) is over United's width by 0.25 in and at or under for "
        "American and Frontier. The Travelpro Crew Classic UnderSeat Tote ($108.00, 16.25 x 10.0 x "
        "9.0 in) is at or under for United and over on depth by 1.0 in for American and Frontier. "
        "Same rule as the carry-on table: published dimensions against published limits, not a "
        "measurement by us and not a promise about the space under any seat.</p></div>"
    )
    return two_boxes + catalog_matrix + three_exact + checked_bags + personal_items


def airline_page():
    use_sid("guide", "carry-on-size-rules")
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (site_href("best"), "Best of"), (None, "Carry-on size rules")])
    # Official airline pages checked December 14, 2026. Ordinary editorial
    # citations, not affiliate links. Spirit ceased operations May 2, 2026,
    # so its row was removed December 15, 2026.
    airlines = [
        ("Delta", "22 x 14 x 9 in; 45 linear in", "Wheels and handles included. No weight or numeric personal-item limit stated; personal item must fit under the seat. Small Delta Connection planes, partners, and full bins can be stricter.", "https://www.delta.com/us/en/baggage/carry-on-baggage"),
        ("American", "22 x 14 x 9 in", "Wheels and handles included; must fit the airport sizer. Personal item 18 x 14 x 8 in. Some airports, planes, and regional flights can be stricter.", "https://www.aa.com/web/i18n/travel-info/baggage/carry-on-baggage.html"),
        ("United", "22 x 14 x 9 in", "Wheels and handles included. Personal item 17 x 10 x 9 in. Basic Economy is usually personal item only.", "https://www.united.com/en/us/fly/baggage.html"),
        ("JetBlue", "22 x 14 x 9 in", "Wheels and handles included; no current weight restriction stated. Personal item 17 x 13 x 8 in.", "https://www.jetblue.com/help/carry-on-bags"),
        ("Alaska", "22 x 14 x 9 in", "Wheels and handles included. No numeric personal-item limit on the page read; anything additional or larger must be checked.", "https://www.alaskaair.com/content/travel-info/fly-alaska/travel-tips"),
        ("Southwest", "24 x 16 x 10 in", "External dimensions. No numeric personal-item limit shown; bags must stow under the seat or overhead.", "https://www.southwest.com/html/customer-service/travel-fees.html"),
        ("Frontier", "24 x 16 x 10 in; 35 lb max", "Personal item 14 x 18 x 8 in including handles, wheels, and straps. A carry-on is usually purchased or in a bundle.", "https://faq.flyfrontier.com/help/bags-seats-general-info-what-are-the-sizes-and-weight-limits-for-bags"),
    ]
    rows = ""
    for name, limit, caveat, url in airlines:
        source = f"<a rel='noopener' target='_blank' href='{e(url)}'>{e(name)} official page</a><br>Checked December 14, 2026" if url else "Checked December 14, 2026"
        rows += f"<tr><th>{e(name)}</th><td data-label='Carry-on max'>{e(limit)}</td><td data-label='Caveats'>{e(caveat)}</td><td data-label='Source'>{source}</td></tr>"
    faqs = [(
        "Which airlines publish a 22 x 14 x 9 inch carry-on box?",
        "Delta, American, United, JetBlue, and Alaska did on the official pages we checked on December 14, 2026. Delta also caps the total at 45 linear inches.",
    ), (
        "Does fitting the published box guarantee my bag flies in the cabin?",
        "No. Regional planes, basic fares, partner flights, sizers, and full bins can change the outcome. Treat this as planning math, not a promise at the gate.",
    )]
    body = (
        "<h1>Carry-on size chart by airline</h1>"
        "<p>Airline limits change, and the number that counts is the outside of the bag, wheels and handles included where the airline says so. "
        "We checked each airline's own page on December 14, 2026 and print only what we could read there.</p>"
        "<p>Five airlines we checked use the same box: Delta, American, United, JetBlue, and Alaska all publish 22 x 14 x 9 inches. "
        "Delta also caps the total at 45 linear inches. Southwest and Frontier publish a larger 24 x 16 x 10 inch box, and Frontier adds a 35 pound limit.</p>"
        "<div class='box'><table class='stack'><thead><tr><th>Airline</th><th>Carry-on max</th><th>Caveats</th><th>Source</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
        "<div class='box'><h2 style='margin-top:0'>What that means for three bags we compare</h2>"
        "<p>On maker dimensions, not measurements by us, none of these three strictly fits the 22 x 14 x 9 inch box. "
        "Away The Carry-On (22 x 14.4 x 9.1 in, 45.5 linear inches) is 0.4 in too wide and 0.1 in too deep. "
        "The LEVEL8 Voyageur (21.3 x 15.1 x 9.8 in, 46.2 linear inches) is 1.1 in too wide and 0.8 in too deep. "
        "The Travelpro Platinum Elite (23.5 x 14.5 x 9 in, 47.0 linear inches before expansion) is 1.5 in too long and 0.5 in too wide. "
        "All three also exceed Delta's 45 linear inch cap.</p>"
        "<p>All three fit Southwest and Frontier's stated 24 x 16 x 10 inch box on maker dimensions, the Travelpro only before expansion. "
        "Frontier's 35 pound packed-weight limit still applies. Dimension order and a physical sizer may matter, and real enforcement can differ.</p>"
        + "<p>For the full maker specs and prices behind that math, see our <a href='" + site_href("vs/level8-voyageur-vs-away") + "'>LEVEL8 Voyageur vs Away comparison</a> and <a href='" + site_href("vs/travelpro-platinum-elite-vs-away") + "'>Travelpro Platinum Elite vs Away comparison</a>, or the <a href='" + site_href("best/best-carry-on-luggage") + "'>Away, LEVEL8 Voyageur and Travelpro Platinum Elite carry-ons sorted by price</a>.</p></div>"
        + fit_depth_sections()
        + faq_html(faqs)
        + "<p class='chips'><a href='" + site_href("best/best-carry-on-luggage") + "'>Best carry-on luggage sorted by listed price</a>"
        + "<a href='" + site_href("luggage/travelpro-platinum-elite-carry-on-spinner") + "'>Travelpro Platinum Elite carry-on</a></p>"
    )
    desc = "Carry-on luggage size and dimensions chart for seven airlines, checked on official pages December 14, 2026, with fit math for three bags."
    page("guides/carry-on-size-rules", "Carry-on luggage size chart: dimensions by airline", desc, body, [crumb_ld, faq_ld(faqs)], crumbs_html=crumb_html, lastmod="2026-12-18", og_image="media/products/level8-voyageur-carry-on-20.jpg")

def static_pages():
    use_sid("about", "")
    about_body = (
        f"<h1>About {e(NAME)}</h1>"
        f"<p>{e(NAME)} is a luggage and travel-accessory deal site run by {e(OWNER)}. "
        "Each deal shows a price and the measurements copied from the maker's own product page.</p>"
        "<p>A price appears only when it was on that page. If it was not, the deal says to check today's price and does not guess a number.</p>"
        "<p>How this site is made: pages are generated from a product catalog, and an automated daily job re-reads merchant prices. Measurements and comparison notes come from maker pages, not hands-on testing, unless a page explicitly says otherwise. Automation keeps prices current; it does not create test results or ratings.</p>"
        f"<p>Buttons leave this site and open the maker's page. If a page contains a paid link, that page says so above its first product button. "
        f"<a href='{site_href('disclosure')}'>Affiliate disclosure</a>.</p>"
    )
    page("about", f"About {NAME}", f"{NAME} is owned by {OWNER}. Prices are copied from each maker's product page, and we do not guess a number.", about_body, crumbs_html=crumbs([(site_href(""), "Deals"), (None, "About")])[0])

    use_sid("privacy", "")
    privacy = (
        "<h1>Privacy</h1>"
        f"<p>{e(NAME)} is a static site. It does not ask you to create an account or sign up for email, and this version does not set analytics cookies or embed an analytics tracker.</p>"
        "<h2>Paid links and Awin</h2>"
        "<p>Product buttons open another site. If a page contains a paid link, that page says so above its first product button, and a tracked button is labelled &ldquo;Paid link&rdquo;. Those tracked buttons go through Awin, an affiliate marketing network, before reaching the merchant.</p>"
        "<p>If you click a tracked button, Awin and the merchant may process referral and click information and, if you buy something, transaction information, so the referral can be attributed, performance can be reported, and any commission can be worked out. Awin says its tracking uses cookies and other methods such as device fingerprinting, and that the data is pseudonymous and largely technical, including browser or device attributes such as screen size or resolution and user configurations. The merchant also processes the information you give the merchant when you shop there. We may see Awin reports about clicks, transactions, and commission.</p>"
        "<p>Cookies may be set by Awin or the merchant after you click. Their own privacy policies govern the records they keep, including how long they keep them.</p>"
        "<h2>Your choices</h2>"
        "<p>You do not have to click a tracked button. You can also use your browser controls to block or delete cookies, and Awin provides an <a href=\"https://www.awin.com/us/legal/optout\">opt-out page for its tracking technologies</a>.</p>"
        "<p>Depending on where you live, you may have rights over personal information about you. To ask about this site, email the site owner through the contact published with the domain registration. This page does not collect that message itself. For records held by Awin or a merchant, contact them through their own privacy policies.</p>"
    )
    page("privacy", f"Privacy · {NAME}", f"{NAME} is a static site with no accounts and no analytics cookies. Tracked Paid link buttons go through Awin.", privacy, crumbs_html=crumbs([(site_href(""), "Deals"), (None, "Privacy")])[0], lastmod="2026-12-15")

    use_sid("disclosure", "")
    disclosure = (
        "<h1>Affiliate disclosure</h1>"
        f"<p>{e(NAME)} is owned by {e(OWNER)}. "
        "If a page contains a paid link, that page says so above its first product button.</p>"
        "<p>A button opens the maker's own product page. The price on that page is the one that matters.</p>"
    )
    page("disclosure", f"Affiliate disclosure · {NAME}", f"If a page on {NAME} contains a paid link, that page says so above its first product button.", disclosure, crumbs_html=crumbs([(site_href(""), "Deals"), (None, "Disclosure")])[0])


def home():
    use_sid("home", "")
    checked = checked_label({"checked": CHECKED})
    carry = [p for p in PRODUCTS if p["category"] == "carry-on" and p["role"] == "affiliate" and resolved_currency(p) == "USD" and resolved_price(p) and listed(p)]
    carry.sort(key=lambda p: resolved_price(p))
    groups = [
        ("Carry-ons with a dollar price", [p for p in carry]),
        ("Checked luggage with a dollar price", [p for p in PRODUCTS if p["category"] == "checked" and resolved_currency(p) == "USD" and resolved_price(p) and p["role"] == "affiliate" and listed(p)]),
        ("Horizn Studios, listed in euros", [p for p in PRODUCTS if p["merchant"] == "horizn" and listed(p)]),
        ("Underseat, backpacks, and packing cubes", [p for p in PRODUCTS if p["category"] in ("underseat", "backpack", "packing-cube", "weekender", "duffel") and p["role"] == "affiliate" and listed(p)]),
    ]
    sections = ""
    for heading, rows in groups:
        rows = sorted(rows, key=lambda p: resolved_price(p) or 10**9)
        sections += f"<h2>{e(heading)}</h2><div class='grid'>" + "".join(card(p) for p in rows) + "</div>"
    faqs = [(
        "Where do the prices come from?",
        f"Prices checked {checked}. Each figure was copied from the maker's public product page. A model without that reading shows Check today's price instead of a number.",
    ), (
        "Where does the button go?",
        "It opens the maker's own product page.",
    )]
    crumb_html = ""
    body = (
        "<h1>Holiday luggage gifts: carry-ons, weekenders, packing cubes</h1>"
        f"<p class='sub'>Luggage and travel bags for holiday gifts. Prices checked {e(checked)}. A figure is printed only when that maker's page showed it.</p>"
        "<section class='box' id='holiday-gifts'><h2 style='margin-top:0'>Holiday travel gifts</h2>"
        "<p>December lists of carry-ons, weekenders, and packing cubes already in the catalog. "
        "Each card uses the price from that product page.</p>"
        f"<div class='chips'><a href='{site_href('gifts/holiday-travel-gifts')}'>Holiday travel gifts</a>"
        f"<a href='{site_href('gifts')}'>Luggage gifts</a>"
        f"<a href='{site_href('gifts/graduation-travel-gifts')}'>Graduation travel gifts</a></div></section>"
        + level8_disclosure([p for _, rows in groups for p in rows])
        + "<section class='box'><h2 style='margin-top:0'>Start with the size rules and the comparisons</h2>"
        "<p>Check the carry-on box your airline publishes before you compare prices, then compare the same bags side by side.</p>"
        f"<div class='chips'><a href='{site_href('guides/carry-on-size-rules')}'>Carry-on size rules by airline</a>"
        f"<a href='{site_href('vs/level8-voyageur-vs-away')}'>LEVEL8 Voyageur vs Away The Carry-On</a>"
        f"<a href='{site_href('vs/travelpro-platinum-elite-vs-away')}'>Travelpro Platinum Elite vs Away The Carry-On</a>"
        f"<a href='{site_href('best/away-alternatives')}'>Away The Carry-On alternatives</a></div></section>"
        + sections
        + "<p class='chips'>"
        + "".join(f"<a href='{site_href(path)}'>{e(label)}</a>" for path, label in (
            ("gifts/holiday-travel-gifts", "Holiday travel gifts"),
            ("gifts", "Luggage gifts"),
            ("best/best-carry-on-luggage", "Carry-on luggage sorted by price"),
            ("best/best-checked-luggage", "Checked luggage sorted by price"),
            ("best/best-luggage-under-200", "Luggage under $200 sorted by price"),
            ("best/best-underseat-bags", "Underseat bags"),
            ("best/away-alternatives", "Away alternatives"),
            ("vs/travelpro-platinum-elite-vs-away", "Travelpro vs Away"),
            ("vs/level8-voyageur-vs-away", "LEVEL8 vs Away"),
            ("guides/carry-on-size-rules", "Carry-on size rules"),
            ("gifts/graduation-travel-gifts", "Graduation gifts"),
        ))
        + "</p>"
        + faq_html(faqs)
    )
    desc = f"Holiday luggage gifts for December 2026. Prices from Travelpro, LEVEL8, Horizn Studios, Stuart & Lau, and ROAM Luggage, checked {checked_label({'checked': CHECKED})}."
    page("index.html", "Holiday luggage gifts: carry-ons, weekenders, packing cubes", desc, body, [faq_ld(faqs)], crumbs_html=crumb_html, lastmod=hub_lastmod(PRODUCTS), og_image="media/products/stuart-monaco-weekender.jpg")


def sort_price(rows):
    return sorted(rows, key=lambda p: (0 if resolved_currency(p) == "USD" else 1, resolved_price(p) or 10**9, p["id"]))


def savings_amount(product):
    """Compare-at minus listed price, only when both numbers are already stored and the compare-at is higher."""
    price = resolved_price(product)
    was = compare_at(product)
    if price is None or was is None:
        return None
    return round(was - price, 2)


def money_amount(amount, currency):
    if currency == "USD":
        return f"${amount:,.2f}"
    if currency == "EUR":
        return f"€{amount:,.2f}"
    raise SystemExit(f"unknown currency {currency}")


def deals_with_savings():
    """Biggest stored gap first, dollars as a group, then euros. No currency conversion."""
    rows = [p for p in PRODUCTS if savings_amount(p) is not None and plain_product_url(p)]
    rows.sort(key=lambda p: (
        0 if resolved_currency(p) == "USD" else 1,
        -savings_amount(p),
        p["id"],
    ))
    return rows


def black_friday_page():
    """Keep the old seasonal URL as an archive notice, without a duplicated catalog."""
    use_sid("bf", "black-friday-luggage-deals")
    crumb_html, crumb_ld = crumbs([
        (site_href(""), "Deals"),
        (site_href("gifts/holiday-travel-gifts"), "Holiday travel gifts"),
        (None, "December luggage"),
    ])
    checked = checked_label({"checked": CHECKED})
    faqs = [
        (
            "Where are the current prices?",
            f"Prices checked {checked}. This address is an archive of the November roundup. Current lists are linked from this page.",
        ),
        (
            "Does a compare-at mean a holiday sale?",
            "Only when that maker's product page still shows a higher compare-at next to the current price. This site does not add a was price of its own.",
        ),
    ]
    current = (
        ("guides/carry-on-size-rules", "Carry-on size rules by airline"),
        ("vs/level8-voyageur-vs-away", "LEVEL8 Voyageur vs Away"),
        ("vs/travelpro-platinum-elite-vs-away", "Travelpro Platinum Elite vs Away"),
        ("best/best-carry-on-luggage", "Carry-on luggage sorted by price"),
        ("best/best-checked-luggage", "Checked luggage sorted by price"),
        ("best/best-luggage-under-200", "Luggage under $200 sorted by price"),
        ("gifts/holiday-travel-gifts", "Holiday travel gifts"),
    )
    body = (
        "<h1>Holiday luggage deals, December 2026</h1>"
        "<p>Black Friday 2026 luggage deals (archive). This address stays up so older links still open. "
        "Black Friday 2026 was November 27, and Cyber Monday was November 30. It is not a current sale. "
        "The duplicated product catalog that used to sit here has been removed.</p>"
        "<div class='box'><h2 style='margin-top:0'>Current guide, comparisons, and lists</h2>"
        "<div class='chips'>"
        + "".join(
            f"<a href='{site_href(path)}'>{e(label)}</a>" for path, label in current
        )
        + "</div></div>"
        + faq_html(faqs)
    )
    title = "Holiday luggage deals, December 2026"
    desc = "Archive of the November 2026 luggage roundup, with links to the current airline guide, comparisons, and price-sorted lists."
    page(
        "black-friday-luggage-deals",
        title,
        desc,
        body,
        [crumb_ld, faq_ld(faqs)],
        crumbs_html=crumb_html,
        lastmod="2026-12-15",
        canonical=abs_url("gifts/holiday-travel-gifts"),
    )
    print("archive black-friday-luggage-deals items=0")


def hubs():
    best_index_links = []
    def remember(slug, title):
        best_index_links.append((slug, title))

    carry_ids = [
        "travelpro-maxlite-5-carry-on-rollaboard",
        "travelpro-maxlite-5-compact-carry-on-spinner",
        "travelpro-maxlite-5-carry-on-spinner",
        "travelpro-maxlite-5-international-carry-on-spinner",
        "level8-luminous-carry-on-20",
        "level8-road-runner-carry-on-20",
        "travelpro-crew-classic-carry-on-rollaboard",
        "level8-hegent-carry-on-20",
        "travelpro-crew-classic-carry-on-spinner",
        "level8-voyageur-carry-on-20",
        "travelpro-platinum-elite-compact-hardside-spinner",
        "travelpro-platinum-elite-carry-on-hardside-spinner",
        "travelpro-platinum-elite-carry-on-spinner",
        "horizn-h5-essential",
        "horizn-h5-pro",
        "horizn-m5-pro",
    ]
    remember("best-carry-on-luggage", "Carry-on luggage sorted by price")
    best_page(
        "best-carry-on-luggage",
        "Carry-on luggage sorted by price, cheapest first",
        "Carry-on luggage sorted by price, cheapest first inside each currency, dollars before Horizn euros. Maker-page prices; not a lab ranking.",
        "These are carry-on models whose price we could read on the maker's page. The order is the listed price, low to high inside each currency. It is not a score from a test.",
        sort_price([BY_ID[i] for i in carry_ids]),
        og_image="media/products/travelpro-maxlite-5-carry-on-spinner.jpg",
    )
    checked_ids = [
        "travelpro-maxlite-5-medium-check-in-spinner",
        "level8-luminous-checked-24",
        "travelpro-maxlite-5-large-check-in-spinner",
        "travelpro-crew-classic-medium-check-in-spinner",
        "travelpro-crew-classic-large-check-in-spinner",
        "level8-voyageur-checked-28",
        "travelpro-platinum-elite-medium-hardside-spinner",
        "travelpro-platinum-elite-large-hardside-spinner",
        "travelpro-platinum-elite-medium-check-in-spinner",
        "travelpro-platinum-elite-large-check-in-spinner",
        "horizn-h6-essential",
        "horizn-h7-pro",
    ]
    remember("best-checked-luggage", "Checked luggage sorted by price")
    best_page(
        "best-checked-luggage",
        "Checked luggage sorted by price",
        "Checked luggage sorted by listed price inside each currency, dollars first. Prices copied from Travelpro, LEVEL8, or Horizn Studios; not a test score.",
        "Checked suitcases we could price from the maker's page. Dollar listings come first. Horizn Studios prices stay in euros.",
        sort_price([BY_ID[i] for i in checked_ids]),
    )
    under = [
        p for p in PRODUCTS
        if p["role"] == "affiliate" and p["category"] in ("carry-on", "checked", "underseat")
        and resolved_currency(p) == "USD" and resolved_price(p) is not None and resolved_price(p) < 200
    ]
    remember("best-luggage-under-200", "Luggage under $200 sorted by price")
    best_page(
        "best-luggage-under-200",
        "Luggage under $200 sorted by price",
        "Luggage under $200 sorted by listed dollar price. Suitcases and underseat bags only; euro prices are not converted and this is not a test ranking.",
        "Included when the price we read was in US dollars and under 200. Horizn Studios prices are in euros and are not converted into this list. Packing cubes are listed with accessories instead.",
        sort_price(under),
    )
    underseat = [p for p in PRODUCTS if p["category"] == "underseat" and p.get("url")]
    remember("best-underseat-bags", "Best underseat bags")
    best_page(
        "best-underseat-bags",
        "Best underseat bags",
        "Underseat totes and rolling underseat bags from Travelpro, with the price and size copied from each product page.",
        "Travelpro underseat bags we could price. Airline personal-item limits differ, so compare the listed overall size with the airline's current rule.",
        sort_price(underseat),
    )
    cubes = [p for p in PRODUCTS if p["category"] == "packing-cube"]
    remember("packing-cubes", "Packing cubes")
    best_page(
        "packing-cubes",
        "Packing cubes",
        "Packing cube sets sold by Travelpro and LEVEL8, with the price copied from each product page. Dimensions appear only when that page listed them.",
        "Travelpro Essentials and LEVEL8 packing-cube sets. The price is the one on the product page. A set without published measurements does not get a guessed size.",
        sort_price(cubes),
    )
    packs = [p for p in PRODUCTS if p["category"] == "backpack" and p.get("url")]
    remember("travel-backpacks", "Travel backpacks")
    best_page(
        "travel-backpacks",
        "Travel backpacks",
        "Travel and laptop backpacks from Travelpro and Stuart & Lau, with listed prices and the measurements each product page published.",
        "Backpacks those merchants sell, priced from their own pages. This is not a comfort ranking.",
        sort_price(packs),
    )
    alt_ids = [
        "travelpro-maxlite-5-carry-on-spinner",
        "level8-luminous-carry-on-20",
        "level8-voyageur-carry-on-20",
        "travelpro-platinum-elite-carry-on-spinner",
        "away-the-carry-on",
        "away-the-bigger-carry-on",
        "monos-carry-on-pro",
        "beis-carry-on-roller",
        "calpak-hue-carry-on",
        "briggs-riley-baseline-essential-22",
    ]
    remember("away-alternatives", "Away alternatives")
    best_page(
        "away-alternatives",
        "Away alternatives",
        "Away The Carry-On lined up with priced Travelpro and LEVEL8 carry-ons, plus Monos, Béis, Calpak, and Briggs & Riley.",
        "Away, Travelpro, LEVEL8, Monos, Béis, Calpak, and Briggs & Riley carry-ons, with the price each brand's page showed. Samsonite Freeform and Tumi are not listed because we do not have a verified product page or price for them.",
        sort_price([BY_ID[i] for i in alt_ids]),
        extra=(
            "<p class='meta'>A dash in Listed size means size not verified "
            "in the maker's official page text we rechecked on December 15, "
            "2026, so we do not guess one.</p>"
        ),
    )

    use_sid("best", "index")
    links_html = "".join(f"<a href='{site_href('best/'+slug)}'>{e(title)}</a>" for slug, title in best_index_links)
    links_html += f"<a href='{site_href('vs/travelpro-platinum-elite-vs-away')}'>Travelpro vs Away</a>"
    links_html += f"<a href='{site_href('vs/level8-voyageur-vs-away')}'>LEVEL8 vs Away</a>"
    links_html += f"<a href='{site_href('guides/carry-on-size-rules')}'>Carry-on size rules by airline</a>"
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (None, "Best of")])
    page(
        "best",
        "Best of luggage guides",
        "Carry-on, checked, under-$200, underseat, packing cube, backpack, and Away-alternative guides built from prices we read on merchant pages.",
        f"<h1>Best of</h1><p>Guides sort checked prices. They do not award test scores.</p><div class='chips'>{links_html}</div>",
        [crumb_ld],
        crumbs_html=crumb_html,
    )

    vs_page(
        "travelpro-platinum-elite-vs-away",
        "Travelpro Platinum Elite vs Away The Carry-On",
        "travelpro-platinum-elite-carry-on-spinner",
        "away-the-carry-on",
        "Travelpro Platinum Elite carry-on spinner and Away The Carry-On. The table uses the price and the measurements each product page listed.",
    )
    vs_page(
        "level8-voyageur-vs-away",
        "LEVEL8 Voyageur vs Away The Carry-On",
        "level8-voyageur-carry-on-20",
        "away-the-carry-on",
        "LEVEL8 Voyageur Carry-On and Away The Carry-On. The table uses the price and the measurements each product page listed.",
    )

    gift_page(
        "graduation-travel-gifts",
        "Graduation travel gifts",
        "Graduation travel gifts with a price from Travelpro, LEVEL8, or Stuart & Lau: a carry-on, an underseat tote, backpacks, and packing cubes.",
        "A short list for a graduate who is about to travel. Each price is the one on the merchant page. This is not a ranking of what graduates prefer.",
        [
            "level8-luminous-carry-on-20",
            "travelpro-maxlite-5-carry-on-spinner",
            "travelpro-crew-classic-underseat-tote",
            "travelpro-essentials-sparepack-backpack",
            "stuart-crosby-backpack",
            "travelpro-essentials-packing-cubes-sml",
        ],
        "For a graduate, start with what they will actually carry: a wheeled carry-on for flights, a backpack or underseat tote for daily and short trips, or packing cubes when the budget is small or they already own a case. Airline size rules matter more than the occasion, so check the maker dimensions against their airline.",
    )
    gift_page(
        "holiday-travel-gifts",
        "Holiday travel gifts, December 2026",
        "Holiday travel gifts for December 2026: a carry-on, a weekender, a duffel, packing cubes, and a cabin case, with prices copied from each maker.",
        "December shopping list of travel bags already in the catalog. A price is shown only when that maker's page had one. Nothing here is marked as a tested best gift.",
        [
            "travelpro-platinum-elite-carry-on-spinner",
            "level8-voyageur-carry-on-20",
            "stuart-monaco-weekender",
            "stuart-tabitomo-duffel",
            "level8-packing-cubes-4",
            "horizn-h5-essential",
        ],
        "For a holiday gift, set the budget first, then avoid duplicating a bag they already own. A carry-on only works if its maker dimensions suit their airline; a weekender or duffel suits short trips without wheels; packing cubes are the lower-budget add-on. Euro prices stay in euros and are not converted.",
    )
    use_sid("gifts", "index")
    gift_html, gift_ld = crumbs([(site_href(""), "Deals"), (None, "Gifts")])
    page(
        "gifts",
        "Luggage gifts, December 2026",
        "Holiday and graduation luggage gift lists for December 2026. Each pick uses a price copied from the merchant product page.",
        "<h1>Luggage gifts</h1>"
        f"<p class='sub'>Holiday travel gifts and graduation travel gifts for December 2026. Prices checked {e(checked_label({'checked': CHECKED}))}.</p>"
        "<div class='chips'>"
        f"<a href='{site_href('gifts/holiday-travel-gifts')}'>Holiday travel gifts</a>"
        f"<a href='{site_href('gifts/graduation-travel-gifts')}'>Graduation travel gifts</a></div>",
        [gift_ld],
        crumbs_html=gift_html,
        lastmod=hub_lastmod(PRODUCTS),
    )


def brand_pages():
    groups = {}
    for p in PRODUCTS:
        groups.setdefault(p["merchant"], []).append(p)
    chips = []
    for key, rows in groups.items():
        merchant = MERCHANTS[key]
        use_sid("brand", key)
        rows = [p for p in rows if listed(p)]
        rows = sorted(rows, key=lambda p: (p["category"], resolved_price(p) or 10**9))
        crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (site_href("brands"), "Brands"), (None, merchant["name"])])
        page_title = merchant["name"] if merchant["name"].lower().endswith("luggage") else f"{merchant['name']} luggage"
        if rows:
            note = f"Prices checked {checked_label({'checked': CHECKED})}."
            disclosure = (
                "<p class='meta'>Disclosure: if you buy through the LEVEL8 buttons "
                "for the Voyageur Carry-On, Voyageur Checked, Luminous Textured "
                "Carry-On, Luminous Textured Checked, or Hegent Carry-On, we earn "
                "a commission from LEVEL8. The Road Runner and packing-cube "
                "buttons are plain links and do not pay us.</p>"
                if key == "level8" else ""
            )
            comparison = level8_brand_table() if key == "level8" else ""
            body = f"<h1>{e(merchant['name'])}</h1><p>{e(note)}</p>{disclosure}{comparison}<div class='grid'>" + "".join(card(p) for p in rows) + "</div>"
            if merchant["name"].lower().endswith("luggage"):
                desc = f"{merchant['name']} on {NAME}. Prices checked {checked_label({'checked': CHECKED})}, copied from the maker's product page."
            else:
                desc = f"{merchant['name']} luggage on {NAME}. Prices checked {checked_label({'checked': CHECKED})}, copied from the maker's product page."
        else:
            body = f"<h1>{e(merchant['name'])}</h1><p>We do not have a verified product page or a listed price for {e(merchant['name'])} yet.</p>"
            desc = f"{merchant['name']} on {NAME}. We do not have a verified product page or a listed price for this brand yet."
        page(f"brands/{key}", page_title, desc[:170], body, [crumb_ld], index=bool(rows), crumbs_html=crumb_html, lastmod=hub_lastmod(rows))
        if rows:
            chips.append((key, merchant["name"]))
    use_sid("brand", "index")
    crumb_html, crumb_ld = crumbs([(site_href(""), "Deals"), (None, "Brands")])
    links_html = "".join(f"<a href='{site_href('brands/'+key)}'>{e(label)}</a>" for key, label in chips)
    page("brands", "Luggage brands", "Brand pages for Travelpro, LEVEL8, Horizn Studios, Stuart & Lau, and ROAM Luggage, plus Away, Monos, Béis, Calpak, and Briggs & Riley.", f"<h1>Brands</h1><div class='chips'>{links_html}</div>", [crumb_ld], crumbs_html=crumb_html, lastmod="2026-12-15")


def category_indexes():
    labels = {
        "carry-on": ("Carry-on luggage", "Carry-on suitcases with a product page. Prices are shown only when we read them on that page."),
        "checked": ("Checked luggage", "Checked suitcases with a product page. Prices are shown only when we read them on that page."),
        "underseat": ("Underseat bags", "Underseat totes and rolling underseat bags with a listed price from Travelpro."),
    }
    for slug, (title, intro) in labels.items():
        rows = [p for p in PRODUCTS if p["category"] == slug and listed(p)]
        rows = sort_price(rows)
        category_page(slug, title, intro, intro, rows)
    accessories = [p for p in PRODUCTS if p["category"] in ("packing-cube", "backpack", "weekender", "duffel")]
    category_page(
        "accessories",
        "Travel accessories",
        "Packing cubes, travel backpacks, a weekender, and a duffel from Travelpro, LEVEL8, and Stuart & Lau, with prices from their product pages.",
        "Accessories those merchants sell. Suitcases stay on the carry-on and checked pages.",
        sort_price(accessories),
    )


def write_meta():
    today = date_of(CHECKED) or CONTENT_UPDATED
    urls = []
    seen = set()
    for url in PAGES:
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    origin = f"{BASE}{PREFIX}"
    sm_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for url in urls:
        if not url.startswith("https://") or not url.startswith(origin):
            raise SystemExit(f"sitemap URL is not on the site origin: {url}")
        # XML escaping only. html.escape also rewrites quotes, which a <loc> must not contain.
        loc = (url.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        lastmod = PAGE_LASTMOD.get(url)
        if lastmod and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(lastmod)):
            raise SystemExit(f"sitemap lastmod is not a date: {url} {lastmod}")
        sm_lines.append("  <url>")
        sm_lines.append(f"    <loc>{loc}</loc>")
        if lastmod:
            sm_lines.append(f"    <lastmod>{lastmod}</lastmod>")
        sm_lines.append("  </url>")
    sm_lines.append("</urlset>")
    sm_lines.append("")
    with open(os.path.join(OUT, "sitemap.xml"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(sm_lines))
    sitemap_url = origin + "/sitemap.xml"
    robots = (
        "User-agent: *\n"
        "Allow: /\n"
        "\n"
        f"Sitemap: {sitemap_url}\n"
    )
    with open(os.path.join(OUT, "robots.txt"), "w", encoding="utf-8") as handle:
        handle.write(robots)
    with open(os.path.join(OUT, "favicon.svg"), "w", encoding="utf-8") as handle:
        handle.write(FAVICON_SVG)
    lines = [f"# {NAME}", f"# Owned by {OWNER}", f"# Prices checked {today}", ""]
    for url in urls:
        lines.append(url)
    with open(os.path.join(OUT, "llms.txt"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    items = []
    for title, url, desc in FEED:
        items.append(
            f"<item><title>{e(title)}</title><link>{e(url)}</link><guid>{e(url)}</guid><description>{e(desc)}</description></item>"
        )
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<rss version="2.0"><channel><title>{e(NAME)}</title><link>{e(abs_url(""))}</link>'
        f"<description>Checked luggage prices</description>{''.join(items)}</channel></rss>\n"
    )
    with open(os.path.join(OUT, "feed.xml"), "w", encoding="utf-8") as handle:
        handle.write(feed)
    with open(os.path.join(OUT, ".nojekyll"), "w", encoding="utf-8") as handle:
        handle.write("")
    use_sid("404", "")
    page(
        "404.html",
        "Page not found",
        "That page is not on LuggageDealsDaily.",
        f"<h1>Page not found</h1><p><a href='{site_href('')}'>Back to today's deals</a></p>",
        index=False,
        canonical=False,
    )


def approved_awin_href(href):
    """Only the five exact page-scoped LEVEL8 URLs. The URL is not requested."""
    return html.unescape(href) in LEVEL8_AWIN_URLS.values()


def without_approved_awin(text):
    def repl(match):
        if approved_awin_href(match.group(1)):
            return ""
        return match.group(0)
    return re.sub(r'href="(https?://[^"]+)"', repl, text)


def audit():
    banned = ("anrdoezrs.net", "jdoqocy.com", "tkqlhce.com", "dpbolvw.net", "kqzyfj.com", "emjcd.com", "awin1.com", "linksynergy.com", "amazon.", "ebay.com", "walmart.com", "nordstromrack.com", "sephora.com")
    deal_pages = 0
    level8_paid_pages = {}
    for dirpath, _, files in os.walk(OUT):
        for fn in files:
            if not fn.endswith(".html"):
                continue
            text = open(os.path.join(dirpath, fn), encoding="utf-8").read()
            low = without_approved_awin(text).lower()
            for host in banned:
                if host in low:
                    raise SystemExit(f"{fn} contains {host}")
            if "aggregaterating" in low or "reviewcount" in low:
                raise SystemExit(f"{fn} has a rating schema")
            for schema_type in ("Product", "Offer", "ItemList"):
                if f'"@type": "{schema_type}"' in text:
                    raise SystemExit(f"{fn} carries {schema_type} structured data")
            if fn == "index.html" and "luggage" in dirpath:
                pass
            rel = os.path.relpath(os.path.join(dirpath, fn), OUT)
            unescaped = html.unescape(text)
            counts = {
                product_id: unescaped.count(url)
                for product_id, url in LEVEL8_AWIN_URLS.items() if unescaped.count(url)
            }
            if counts:
                level8_paid_pages[rel] = counts
                disclosure_at = text.find("Disclosure:")
                paid_at = min(text.find(url.replace("&", "&amp;")) for url in LEVEL8_AWIN_URLS.values() if url in unescaped)
                if disclosure_at < 0 or disclosure_at > paid_at:
                    raise SystemExit(f"{rel}: paid LEVEL8 link before disclosure")
                paid_anchors = list(re.finditer(r'<a\b[^>]*href="https://www\.awin1\.com/[^"]+"[^>]*>.*?</a>', text))
                label = ' <span class="paid-link">Paid link</span>'
                if len(paid_anchors) != sum(counts.values()) or text.count(label) != len(paid_anchors):
                    raise SystemExit(f"{rel}: paid LEVEL8 link/label counts differ")
                for match in paid_anchors:
                    if 'rel="nofollow sponsored noopener"' not in match.group(0):
                        raise SystemExit(f"{rel}: paid LEVEL8 link without sponsored rel")
                    if not text[match.end():].startswith(label):
                        raise SystemExit(f"{rel}: paid LEVEL8 link without adjacent Paid link label")
            elif ' <span class="paid-link">Paid link</span>' in text:
                raise SystemExit(f"{rel}: Paid link label without a paid LEVEL8 link")
            if rel.startswith("luggage" + os.sep) and fn == "index.html":
                deal_pages += 1
                lead_at = text.find("lead-offer")
                img_at = text.find("<img")
                if lead_at < 0:
                    raise SystemExit(f"{rel}: missing lead offer")
                if img_at >= 0 and img_at < lead_at:
                    raise SystemExit(f"{rel}: photo is above the price")
                if "FAQPage" not in text:
                    raise SystemExit(f"{rel}: missing FAQPage")
                if "sid=" in text.split("data-sid", 1)[-1] and "cj_click" in text:
                    pass
                # Plain buttons must not carry a sid query.
                for href in re.findall(r'href="(https?://[^"]+)"', text):
                    if "sid=" in href:
                        raise SystemExit(f"{rel}: sid query on {href}")
                    if approved_awin_href(href):
                        continue
                    if links.is_tracking_url(href) or links.is_banned_url(href):
                        raise SystemExit(f"{rel}: bad outbound {href}")
    # Exact five URLs above, only on these hub/comparison/brand pages or a
    # product page (its own button and related cards). Counts are not pinned:
    # a price refresh can legitimately move a suitcase in or out of a list.
    allowed_level8_pages = {
        "index.html",
        os.path.join("carry-on", "index.html"),
        os.path.join("checked", "index.html"),
        os.path.join("best", "best-carry-on-luggage", "index.html"),
        os.path.join("best", "best-checked-luggage", "index.html"),
        os.path.join("best", "best-luggage-under-200", "index.html"),
        os.path.join("best", "away-alternatives", "index.html"),
        os.path.join("gifts", "graduation-travel-gifts", "index.html"),
        os.path.join("gifts", "holiday-travel-gifts", "index.html"),
        os.path.join("brands", "level8", "index.html"),
        os.path.join("vs", LEVEL8_VS_AWAY_SLUG, "index.html"),
    }
    unexpected = {
        rel: counts for rel, counts in level8_paid_pages.items()
        if rel not in allowed_level8_pages
        and not (rel.startswith("luggage" + os.sep) and rel.endswith(os.sep + "index.html"))
    }
    if unexpected:
        raise SystemExit(f"LEVEL8 paid links outside allowlist: {unexpected}")
    if level8_paid_pages.get(os.path.join("vs", LEVEL8_VS_AWAY_SLUG, "index.html")) != {LEVEL8_VS_AWAY_PRODUCT_ID: 2}:
        raise SystemExit("LEVEL8 comparison paid links changed")
    if level8_paid_pages.get(os.path.join("brands", "level8", "index.html")) != {product_id: 1 for product_id in LEVEL8_AWIN_URLS}:
        raise SystemExit("LEVEL8 brand paid links changed")
    if deal_pages < 30:
        raise SystemExit(f"only {deal_pages} deal pages")
    sitemap = open(os.path.join(OUT, "sitemap.xml"), encoding="utf-8").read()
    if f"{BASE}{PREFIX}/luggage/" not in sitemap:
        raise SystemExit("sitemap missing luggage URLs")
    if "404" in sitemap:
        raise SystemExit("404 is in the sitemap")
    bf_loc = f"{BASE}{PREFIX}/black-friday-luggage-deals/"
    if f"<loc>{bf_loc}</loc>" not in sitemap:
        raise SystemExit("sitemap missing the Black Friday page")
    import xml.etree.ElementTree as ET
    root = ET.fromstring(sitemap)
    if root.tag != "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset":
        raise SystemExit(f"sitemap root is {root.tag}")
    locs = [node.text or "" for node in root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    not_found = open(os.path.join(OUT, "404.html"), encoding="utf-8").read()
    if 'content="noindex"' not in not_found:
        raise SystemExit("404 page is not noindex")
    if 'rel="canonical"' in not_found:
        raise SystemExit("404 page carries a canonical link")
    for loc in locs:
        rel_path = loc[len(f"{BASE}{PREFIX}/"):]
        fp = os.path.join(OUT, rel_path, "index.html") if rel_path else os.path.join(OUT, "index.html")
        if not os.path.isfile(fp):
            raise SystemExit(f"sitemap URL has no generated page: {loc}")
        txt = open(fp, encoding="utf-8").read()
        if 'content="noindex"' in txt:
            raise SystemExit(f"sitemap URL is noindex: {loc}")
        # Known intentional exception: the Black Friday archive canonicalizes
        # to the holiday travel gifts hub (Scope 2A) and stays in the sitemap.
        if loc == bf_loc:
            continue
        if f'rel="canonical" href="{loc}"' not in txt:
            raise SystemExit(f"sitemap URL is not its own canonical: {loc}")
    if any(not loc.startswith(f"{BASE}{PREFIX}/") and loc != f"{BASE}{PREFIX}/" for loc in locs):
        raise SystemExit("sitemap has a URL outside the site origin")
    robots_txt = open(os.path.join(OUT, "robots.txt"), encoding="utf-8").read()
    if f"Sitemap: {BASE}{PREFIX}/sitemap.xml\n" not in robots_txt:
        raise SystemExit("robots.txt does not point at the sitemap")
    if "Disallow" in robots_txt:
        raise SystemExit("robots.txt disallows a path")
    bf = open(os.path.join(OUT, "black-friday-luggage-deals", "index.html"), encoding="utf-8").read()
    if "FAQPage" not in bf:
        raise SystemExit("archive page missing FAQPage")
    if "Black Friday 2026 luggage deals (archive)" not in bf:
        raise SystemExit("archive page is missing the archive label in the body")
    gift_canon = abs_url("gifts/holiday-travel-gifts")
    if f'rel="canonical" href="{e(gift_canon)}"' not in bf:
        raise SystemExit("archive canonical is not the holiday travel gifts hub")
    if "<article class='card'>" in bf or "awin1.com" in bf:
        raise SystemExit("archive still contains a duplicated catalog or paid link")
    for path in (
        "guides/carry-on-size-rules",
        "vs/level8-voyageur-vs-away",
        "vs/travelpro-platinum-elite-vs-away",
        "best/best-carry-on-luggage",
        "best/best-checked-luggage",
        "best/best-luggage-under-200",
    ):
        if site_href(path) not in bf:
            raise SystemExit(f"archive is missing current link {path}")
    for html_path in (
        os.path.join(dirpath, fn)
        for dirpath, _, files in os.walk(OUT)
        for fn in files
        if fn.endswith(".html")
    ):
        page_html = open(html_path, encoding="utf-8").read()
        for chunk in re.findall(r"<article class='card'>(.*?)</article>", page_html):
            if "<img" in chunk and not chunk.startswith("<img "):
                raise SystemExit(f"card photo is not first in {os.path.relpath(html_path, OUT)}")
    home_html = open(os.path.join(OUT, "index.html"), encoding="utf-8").read()
    if "id='holiday-gifts'" not in home_html or site_href("gifts/holiday-travel-gifts") not in home_html:
        raise SystemExit("home page is missing the holiday gift hub")
    if site_href("gifts") not in home_html:
        raise SystemExit("home page is missing the luggage gifts hub")
    if "Lowest checked carry-on" in home_html:
        raise SystemExit("home still duplicates the carry-on grid")
    if "Prices checked" not in home_html:
        raise SystemExit("home is missing the prices-checked date")
    if "nav-burger" not in home_html or "system-ui" not in home_html:
        raise SystemExit("home is missing the menu or the sans font stack")
    about_html = open(os.path.join(OUT, "about", "index.html"), encoding="utf-8").read()
    for needle in ("catalog.json", "feed.price", "5227635", "advertiser", "commission rate"):
        if needle.lower() in about_html.lower():
            raise SystemExit(f"about page still mentions {needle}")
    banned_copy = ("Affiliate application for", "not an affiliate merchant", "Comparison page.")
    for dirpath, _, files in os.walk(OUT):
        for fn in files:
            if not fn.endswith(".html"):
                continue
            text = open(os.path.join(dirpath, fn), encoding="utf-8").read()
            for phrase in banned_copy:
                if phrase in text:
                    raise SystemExit(f"{os.path.relpath(os.path.join(dirpath, fn), OUT)} still says {phrase}")
    for slug in ("samsonite-freeform", "tumi-carry-on"):
        dead = open(os.path.join(OUT, "luggage", slug, "index.html"), encoding="utf-8").read()
        if 'name="robots" content="noindex"' not in dead:
            raise SystemExit(f"{slug} is missing noindex")
        if f"/luggage/{slug}/" in sitemap:
            raise SystemExit(f"{slug} is still in the sitemap")
        for dirpath, _, files in os.walk(OUT):
            for fn in files:
                if not fn.endswith(".html"):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, fn), OUT)
                if rel == os.path.join("luggage", slug, "index.html"):
                    continue
                text = open(os.path.join(dirpath, fn), encoding="utf-8").read()
                if f"/luggage/{slug}/" in text and "<article class='card'>" in text and f"luggage/{slug}" in text.split("<article class='card'>", 1)[-1]:
                    pass
                if f"href='{site_href('luggage/'+slug)}'" in text or f'href="{site_href("luggage/"+slug)}"' in text:
                    raise SystemExit(f"{rel} still links to {slug}")
    seasonal = re.compile(r"black friday|cyber monday", re.I)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    for url_node in root.findall("sm:url", ns):
        loc = (url_node.find("sm:loc", ns).text or "")
        lastmod_node = url_node.find("sm:lastmod", ns)
        lastmod = (lastmod_node.text or "") if lastmod_node is not None else ""
        if lastmod and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
            raise SystemExit(f"sitemap lastmod is not a date: {loc} {lastmod}")
        if lastmod > datetime.date.today().isoformat():
            raise SystemExit(f"sitemap lastmod is in the future: {loc} {lastmod}")
    for brand in ("samsonite", "tumi"):
        if any(product["merchant"] == brand and listed(product) for product in PRODUCTS):
            continue
        if f"/brands/{brand}/" in sitemap:
            raise SystemExit(f"empty {brand} brand page is still in the sitemap")
        brand_html = open(os.path.join(OUT, "brands", brand, "index.html"), encoding="utf-8").read()
        if 'name="robots" content="noindex"' not in brand_html:
            raise SystemExit(f"empty {brand} brand page is missing noindex")
    if f"<loc>{BASE}{PREFIX}/privacy/</loc>\n    <lastmod>2026-12-15</lastmod>" not in sitemap:
        raise SystemExit("privacy sitemap lastmod is not its December 15, 2026 wording change")
    for slug in ("level8-voyageur-vs-away", "travelpro-platinum-elite-vs-away"):
        vs_html = open(os.path.join(OUT, "vs", slug, "index.html"), encoding="utf-8").read()
        if '"@type": "Product"' in vs_html or '"@type": "Offer"' in vs_html:
            raise SystemExit(f"{slug} still carries Product/Offer structured data")
    stale = {"price": 10, "price_checked": "2020-01-01T00:00:00Z", "price_status": "shown", "currency": "USD"}
    if resolved_price(stale) is not None:
        raise SystemExit("a price older than 72 hours would still render")
    fresh = {"price": 10, "price_checked": datetime.datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "price_status": "shown", "currency": "USD"}
    if resolved_price(fresh) != 10:
        raise SystemExit("a fresh price would not render")
    for dirpath, _, files in os.walk(OUT):
        for fn in files:
            if not fn.endswith(".html"):
                continue
            text = open(os.path.join(dirpath, fn), encoding="utf-8").read()
            title = re.search(r"<title>([^<]*)</title>", text)
            h1 = re.search(r"<h1>([^<]*)</h1>", text)
            og = re.search(r'<meta property="og:title" content="([^"]*)"', text)
            fields = {
                "title": html.unescape(title.group(1)) if title else "",
                "h1": html.unescape(h1.group(1)) if h1 else "",
                "og:title": html.unescape(og.group(1)) if og else "",
            }
            rel = os.path.relpath(os.path.join(dirpath, fn), OUT)
            for name, value in fields.items():
                if seasonal.search(value):
                    raise SystemExit(f"{name} still mentions a past sale event: {rel}: {value}")
            nav = text.split("<nav>", 1)[1].split("</nav>", 1)[0] if "<nav>" in text else ""
            if seasonal.search(nav):
                raise SystemExit(f"nav still names a past sale event: {rel}")
    print(f"built {deal_pages} luggage pages, {len(PAGES)} indexable URLs, origin {BASE}{PREFIX}/")


def copy_product_images():
    src = os.path.join(ROOT, "media", "products")
    dst = os.path.join(OUT, "media", "products")
    if not os.path.isdir(src):
        return
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        if name.endswith(".jpg"):
            shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT, exist_ok=True)
    copy_product_images()
    for product in PRODUCTS:
        render_product(product)
    category_indexes()
    hubs()
    airline_page()
    brand_pages()
    static_pages()
    home()
    black_friday_page()
    write_meta()
    audit()


if __name__ == "__main__":
    main()
