#!/usr/bin/env python3
"""Re-read prices from plain merchant product pages.

Fetches each product URL in data/catalog.json. Never requests an affiliate
tracking URL. A price is stored only when that product page shows one.
A blocked page, a page with no price, or disagreeing price sources clears
the stored price. Compare-at is stored only when the same page shows a
higher list or strikethrough price.
"""
import html
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import links

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "catalog.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_BYTES = 3_000_000
EASTERN = ZoneInfo("America/New_York")
CONTENT_UPDATED = "2026-12-05"
AFFILIATE_KEYS = {
    "awinmid", "awinaffid", "clickref", "ued", "sid", "cjevent",
    "ranmid", "raneaid", "clickid", "irclickid", "partnerid",
}
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)
TYPE_RE = re.compile(r"type\s*=\s*['\"]([^'\"]+)['\"]", re.I)
HOST_LOCKS = {}
HOST_LOCKS_GUARD = threading.Lock()


def now_stamp():
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def eastern_day(stamp):
    text = stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp
    return datetime.fromisoformat(text).astimezone(EASTERN).date().isoformat()


def host_lock(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    with HOST_LOCKS_GUARD:
        return HOST_LOCKS.setdefault(host, threading.Lock())


def encode_url(url):
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def affiliate_query(url):
    parsed = urllib.parse.urlparse(url)
    keys = {key.lower() for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    return keys & AFFILIATE_KEYS


def handle_of(url):
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path or "")
    parts = [part for part in path.split("/") if part]
    if "products" in parts:
        index = parts.index("products")
        if index + 1 < len(parts):
            return parts[index + 1].lower()
    return parts[-1].lower() if parts else ""


def same_product(a, b):
    return bool(a and b and handle_of(a) == handle_of(b))


def as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.replace(",", "").replace("$", "").replace("€", "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", text):
            return float(text)
    return None


def clean_money(value):
    number = round(float(value) + 1e-9, 2)
    if abs(number - round(number)) < 0.001:
        return float(int(round(number)))
    return number


def close(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) <= 0.51


def prefer(a, b):
    if abs(a - b) < 0.001:
        return clean_money(a)
    if abs(a - round(a)) > 0.001:
        return clean_money(a)
    if abs(b - round(b)) > 0.001:
        return clean_money(b)
    return clean_money(a)


def currency_code(value):
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    if code in ("USD", "EUR"):
        return code
    return None


def dollars_or_cents(raw):
    """Shopify variant prices are integer cents. Structured prices are dollars."""
    amount = as_number(raw)
    if amount is None:
        return None
    whole = abs(amount - round(amount)) < 0.001
    if whole and amount >= 1000:
        return amount / 100.0
    return amount


def loads_json(text):
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        try:
            return json.loads(html.unescape(cleaned))
        except json.JSONDecodeError:
            return None


def scripts(page):
    for attrs, body in SCRIPT_RE.findall(page):
        type_match = TYPE_RE.search(attrs)
        kind = type_match.group(1).lower() if type_match else ""
        yield kind, body


def types_of(node):
    raw = node.get("@type")
    values = raw if isinstance(raw, list) else [raw]
    out = []
    for value in values:
        if isinstance(value, str):
            out.append(value.split("/")[-1])
    return out


def collect_products(node, out):
    if isinstance(node, list):
        for item in node:
            collect_products(item, out)
        return
    if not isinstance(node, dict):
        return
    if "Product" in types_of(node):
        out.append(node)
    graph = node.get("@graph")
    if isinstance(graph, list):
        collect_products(graph, out)
    for key, value in node.items():
        if key in ("offers", "@graph"):
            continue
        if isinstance(value, (dict, list)):
            collect_products(value, out)


def iter_offers(offers):
    if isinstance(offers, list):
        for item in offers:
            yield from iter_offers(item)
    elif isinstance(offers, dict):
        yield offers


def availability(value):
    if not isinstance(value, str):
        return None
    low = value.lower()
    if "outofstock" in low or "soldout" in low or "discontinued" in low:
        return False
    if "instock" in low or "limitedavailability" in low or "preorder" in low or "onlineonly" in low:
        return True
    return None


def list_price(offer):
    spec = offer.get("priceSpecification")
    specs = spec if isinstance(spec, list) else [spec]
    for item in specs:
        if not isinstance(item, dict):
            continue
        label = " ".join(types_of(item) + [str(item.get("priceType") or ""), str(item.get("name") or "")])
        low = label.lower()
        if "listprice" in low or "strikethrough" in low or "compare" in low:
            amount = as_number(item.get("price"))
            if amount:
                return amount
    return None


def extract_balanced(text, start, opener, closer):
    if start < 0 or start >= len(text) or text[start] != opener:
        return None
    depth = 0
    in_str = False
    escape = False
    limit = min(len(text), start + 500_000)
    for index in range(start, limit):
        char = text[index]
        if in_str:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
            continue
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return None


def variant_amount(variant):
    price = variant.get("price")
    if isinstance(price, dict):
        amount = as_number(price.get("amount"))
        code = currency_code(price.get("currencyCode") or price.get("currency"))
        return amount, code
    return dollars_or_cents(price), None


def variant_compare(variant, price):
    raw = variant.get("compare_at_price")
    if raw in (None, 0, "0", "0.0"):
        return None
    if isinstance(raw, dict):
        amount = as_number(raw.get("amount"))
    else:
        amount = dollars_or_cents(raw)
    if amount is None or amount <= 0 or price is None:
        return None
    if amount <= price + 0.009:
        return None
    return clean_money(amount)


def shopify_variants(page, handle):
    if not handle:
        return []
    needle = f'"handle":"{handle}"'
    rows = []
    start = 0
    lower_page = page.lower()
    while True:
        index = lower_page.find(needle.lower(), start)
        if index < 0:
            break
        start = index + len(needle)
        window = page[index:index + 120000]
        next_handle = re.search(r'"handle"\s*:\s*"', window[len(needle):])
        limit = next_handle.start() + len(needle) if next_handle else len(window)
        slice_ = window[:limit]
        marker = slice_.find('"variants"')
        if marker < 0:
            continue
        bracket = slice_.find("[", marker)
        if bracket < 0:
            continue
        raw = extract_balanced(slice_, bracket, "[", "]")
        if not raw:
            continue
        data = loads_json(raw)
        if not isinstance(data, list):
            continue
        for variant in data:
            if not isinstance(variant, dict):
                continue
            amount, code = variant_amount(variant)
            if amount is None or amount <= 0 or amount > 20000:
                continue
            rows.append({
                "price": clean_money(amount),
                "compare": variant_compare(variant, amount),
                "available": variant.get("available"),
                "currency": code,
                "names": [
                    value for value in (
                        variant.get("title"), variant.get("name"),
                        variant.get("public_title"), variant.get("option1"),
                        variant.get("option2"), variant.get("option3"),
                    ) if isinstance(value, str) and value.strip()
                ],
            })
    return rows


def reading_from_rows(rows):
    usable = [row for row in rows if row.get("price")]
    if not usable:
        return None
    currencies = {row.get("currency") for row in usable if row.get("currency")}
    if len(currencies) > 1:
        return None
    available = [row for row in usable if row.get("available") is True]
    if available:
        priced_rows = available
        in_stock = True
    elif any(row.get("available") is False for row in usable):
        priced_rows = usable
        in_stock = False
    else:
        priced_rows = usable
        in_stock = None
    if len({row["price"] for row in priced_rows}) > 1:
        # Never store the minimum as an unnamed price; a named
        # price_variant (handled before this) or no price.
        return None
    low_price = min(row["price"] for row in priced_rows)
    at_low = [row for row in priced_rows if abs(row["price"] - low_price) < 0.001]
    compare = None
    for row in at_low:
        if row.get("compare") and row["compare"] > low_price + 0.009:
            compare = row["compare"]
            break
    currency = next((row.get("currency") for row in at_low if row.get("currency")), None)
    return {
        "price": clean_money(low_price),
        "compare_at": clean_money(compare) if compare else None,
        "currency": currency,
        "in_stock": in_stock,
    }


def normalized_variant(value):
    text = html.unescape(str(value)).lower()
    text = text.replace("''", '"').replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[-_/]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def named_variant_reading(rows, wanted):
    """Price only the catalog's named Shopify option; never another size."""
    target = normalized_variant(wanted)
    matched = []
    for row in rows:
        candidates = []
        for name in row.get("names") or []:
            candidates.append(normalized_variant(name))
            candidates.append(normalized_variant(name.split("/", 1)[0]))
        if target in candidates:
            matched.append(row)
    if not matched:
        return None, f"named variant {wanted!r} not found"
    available = [row for row in matched if row.get("available") is True]
    priced = available or matched
    prices = {row["price"] for row in priced}
    if len(prices) != 1:
        return None, f"named variant {wanted!r} has multiple prices"
    currencies = {row.get("currency") for row in priced if row.get("currency")}
    if len(currencies) > 1:
        return None, f"named variant {wanted!r} currencies disagreed"
    price = next(iter(prices))
    compare = next((row["compare"] for row in priced if row.get("compare")), None)
    return {
        "price": clean_money(price),
        "compare_at": clean_money(compare) if compare else None,
        "currency": next(iter(currencies), None),
        "in_stock": True if available else False if any(
            row.get("available") is False for row in matched
        ) else None,
        "source": "shopify-named-variant",
    }, None


def jsonld_rows(page, request_url):
    products = []
    for kind, body in scripts(page):
        if "ld+json" not in kind:
            continue
        data = loads_json(body)
        if data is None:
            continue
        collect_products(data, products)
    matched = []
    for product in products:
        urls = []
        if isinstance(product.get("url"), str):
            urls.append(product["url"])
        for offer in iter_offers(product.get("offers")):
            if isinstance(offer.get("url"), str):
                urls.append(offer["url"])
        if any(same_product(url, request_url) for url in urls):
            matched.append(product)
    if not matched and len(products) == 1:
        matched = products
    if not matched:
        return []
    rows = []
    for product in matched:
        for offer in iter_offers(product.get("offers")):
            amount = as_number(offer.get("price"))
            if amount is None and isinstance(offer.get("priceSpecification"), dict):
                amount = as_number(offer["priceSpecification"].get("price"))
            code = currency_code(offer.get("priceCurrency"))
            if amount is None or amount <= 0 or amount > 20000 or code is None:
                continue
            listed = list_price(offer)
            rows.append({
                "price": clean_money(amount),
                "compare": clean_money(listed) if listed and listed > amount + 0.009 else None,
                "available": availability(offer.get("availability")),
                "currency": code,
            })
    return rows


def parse_jsonld(page, request_url):
    reading = reading_from_rows(jsonld_rows(page, request_url))
    if reading:
        reading["source"] = "json-ld"
        reading["structured_compare"] = reading.get("compare_at") is not None
    return reading


def jsonld_currency(page, request_url):
    """Currency of the matched product's offers, even when their prices
    differ by variant. reading_from_rows rightly refuses to pick one of
    those prices, but a named Shopify variant still needs the page's
    currency, which the offers state explicitly."""
    currencies = {row["currency"] for row in jsonld_rows(page, request_url) if row.get("currency")}
    return next(iter(currencies)) if len(currencies) == 1 else None


def parse_og(page):
    amount = re.search(r"property=['\"]og:price:amount['\"][^>]*content=['\"]([^'\"]+)", page, re.I)
    if not amount:
        amount = re.search(r"content=['\"]([^'\"]+)['\"][^>]*property=['\"]og:price:amount['\"]", page, re.I)
    if not amount:
        return None
    currency = re.search(r"property=['\"]og:price:currency['\"][^>]*content=['\"]([^'\"]+)", page, re.I)
    if not currency:
        currency = re.search(r"content=['\"]([^'\"]+)['\"][^>]*property=['\"]og:price:currency['\"]", page, re.I)
    code = currency_code(currency.group(1) if currency else "")
    number = as_number(amount.group(1))
    if code is None or number is None or number <= 0 or number > 20000:
        return None
    return {"price": clean_money(number), "currency": code, "source": "og:price:amount"}


def visible_text(page):
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", page, flags=re.I | re.S)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(text)


def money_visible(page, amount, currency):
    if amount is None:
        return False
    if currency == "USD":
        forms = [f"${amount:,.2f}", f"${amount:.2f}"]
        if abs(amount - round(amount)) < 0.001:
            forms.append(f"${int(round(amount))}")
    elif currency == "EUR":
        whole = abs(amount - round(amount)) < 0.001
        forms = [f"€{amount:,.2f}", f"€{amount:.2f}", f"{amount:.2f} €", f"{amount:,.2f} €"]
        if whole:
            forms.append(f"€{int(round(amount))}")
    else:
        return False
    visible = visible_text(page)
    return any(form in visible for form in forms)


def block_title(page):
    match = re.search(r"<title>([^<]{0,180})", page, re.I)
    title = html.unescape(match.group(1)).strip().lower() if match else ""
    markers = ("access denied", "just a moment", "attention required", "px-captcha", "access to this page has been denied")
    return title, any(marker in title for marker in markers)


def extract(page, request_url, final_url, product=None):
    if not page:
        return {"status": "blocked", "detail": "empty"}
    title, blocked = block_title(page)
    if blocked or "px-captcha" in page[:2500].lower():
        return {"status": "blocked", "detail": title or "captcha"}
    if handle_of(final_url) and handle_of(request_url) and handle_of(final_url) != handle_of(request_url):
        return {"status": "no-price", "detail": "redirected away from the product url"}
    jsonld = parse_jsonld(page, request_url)
    og = parse_og(page)
    variant_rows = shopify_variants(page, handle_of(request_url))
    wanted = (product or {}).get("price_variant")
    if wanted:
        named, error = named_variant_reading(variant_rows, wanted)
        if error:
            return {"status": "ambiguous", "detail": error}
        currency = named.get("currency") or next(
            (item.get("currency") for item in (jsonld, og) if item and item.get("currency")), None
        ) or jsonld_currency(page, request_url)
        if currency is None:
            return {"status": "no-price", "detail": "named variant had no currency"}
        compare = None if (product or {}).get("compare_at_suppressed") else named.get("compare_at")
        if compare and not money_visible(page, compare, currency):
            compare = None
        return {
            "status": "shown",
            "price": named["price"],
            "compare_at": compare,
            "currency": currency,
            "in_stock": named.get("in_stock"),
            "detail": "shopify-named-variant",
        }
    available_rows = [row for row in variant_rows if row.get("available") is True] or variant_rows
    if len({row["price"] for row in available_rows if row.get("price")}) > 1:
        return {"status": "ambiguous", "detail": "variant prices differ and no price_variant is named"}
    shop = reading_from_rows(variant_rows)
    if shop:
        shop["source"] = "shopify-variant"
    variant_prices = {row["price"] for row in variant_rows}
    sources = [item for item in (jsonld, shop, og) if item]
    if not sources:
        return {"status": "no-price", "detail": "no usd or eur price on the product page"}
    currencies = {item.get("currency") for item in sources if item.get("currency")}
    if len(currencies) > 1:
        return {"status": "ambiguous", "detail": "currencies disagreed"}
    currency = next(iter(currencies), None)
    if currency is None:
        return {"status": "no-price", "detail": "no currency on the product page"}

    def known_variant(amount):
        return any(close(amount, item) for item in variant_prices)

    if shop and jsonld:
        if not close(shop["price"], jsonld["price"]):
            return {"status": "ambiguous", "detail": "product json and json-ld disagreed"}
        price = prefer(shop["price"], jsonld["price"])
        # og can name another color. It has to be one of this product's variant prices.
        if og and not close(og["price"], price) and not known_variant(og["price"]):
            return {"status": "ambiguous", "detail": "og:price disagreed with the structured price"}
    elif shop:
        price = shop["price"]
        if og and not close(og["price"], price) and not known_variant(og["price"]):
            return {"status": "ambiguous", "detail": "og:price disagreed with the product price"}
        if og and close(og["price"], price):
            price = prefer(price, og["price"])
    elif jsonld:
        price = jsonld["price"]
        if og and not close(og["price"], price):
            return {"status": "ambiguous", "detail": "og:price disagreed with json-ld"}
        if og:
            price = prefer(price, og["price"])
    else:
        price = og["price"]

    compare = None
    structured = False
    for item in (jsonld, shop):
        if not item or not item.get("compare_at") or not close(item["price"], price):
            continue
        if item["compare_at"] <= price + 0.009:
            continue
        if item.get("structured_compare"):
            compare = item["compare_at"]
            structured = True
        elif compare is None:
            compare = item["compare_at"]
    if compare and not structured and not money_visible(page, compare, currency):
        compare = None
    if (product or {}).get("compare_at_suppressed"):
        compare = None
    if not money_visible(page, price, currency) and og is None and jsonld is None:
        return {"status": "no-price", "detail": "price was not visible on the page"}
    in_stock = None
    for item in (shop, jsonld):
        if item and close(item.get("price", -1), price) and item.get("in_stock") is not None:
            in_stock = item["in_stock"]
            break
    detail_bits = []
    if jsonld:
        detail_bits.append("json-ld")
    if shop:
        detail_bits.append("shopify-variant")
    if og:
        detail_bits.append("og:price:amount")
    return {
        "status": "shown",
        "price": clean_money(price),
        "compare_at": clean_money(compare) if compare else None,
        "currency": currency,
        "in_stock": in_stock,
        "detail": "+".join(detail_bits),
    }


def curl_once(url):
    with tempfile.TemporaryDirectory() as tmp:
        body_path = str(Path(tmp) / "body")
        header_path = str(Path(tmp) / "headers")
        proc = subprocess.run(
            [
                "curl", "-sS", "--http1.1", "--max-redirs", "0", "--max-time", "35",
                "-A", UA,
                "-H", "Accept: text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "-H", "Accept-Language: en-US,en;q=0.9",
                "-D", header_path,
                "-o", body_path,
                "-w", "%{http_code}",
                url,
            ],
            capture_output=True,
        )
        status_text = proc.stdout.decode("ascii", "replace").strip()
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace")[:180]
            return "error", url, "", err
        try:
            status = int(status_text)
        except ValueError:
            return "error", url, "", status_text
        headers = Path(header_path).read_text(encoding="utf-8", errors="replace")
        body = Path(body_path).read_bytes()[:MAX_BYTES]
        return status, headers, body.decode("utf-8", "replace"), ""


def location_of(headers, current):
    match = re.search(r"(?im)^location:\s*(\S+)", headers)
    if not match:
        return None
    return urllib.parse.urljoin(current, match.group(1).strip())


def fetch(url):
    safe = links.safe_request_url(url)
    if safe is None or affiliate_query(url):
        return "refused", url, ""
    current = encode_url(safe)
    for _hop in range(5):
        if links.safe_request_url(current) is None or affiliate_query(current):
            return "refused", current, ""
        with host_lock(current):
            status, headers, body, err = curl_once(current)
            time.sleep(0.35)
        if status == "error":
            return "error", err or current, ""
        if status in (301, 302, 303, 307, 308):
            nxt = location_of(headers, current)
            if not nxt or links.safe_request_url(nxt) is None or affiliate_query(nxt):
                return "refused", nxt or current, ""
            current = encode_url(nxt)
            continue
        if status == 429:
            return 429, current, ""
        return status, current, body
    return "error", "too many redirects", ""


def fetch_with_retry(url):
    waits = (0, 15, 30)
    last = (0, url, "")
    for wait in waits:
        if wait:
            time.sleep(wait)
        last = fetch(url)
        if last[0] != 429:
            return last
    return last


def read_product(product):
    url = product.get("url")
    if not isinstance(url, str) or not url:
        return {"status": "no-url", "detail": "no product url"}
    if links.safe_request_url(url) is None or affiliate_query(url):
        return {"status": "refused", "detail": "url is not a plain product page"}
    status, final, page = fetch_with_retry(url)
    if status == "refused":
        return {"status": "refused", "detail": "refused tracking url"}
    if status in (401, 403, 429, 503) or status == "error":
        return {"status": "blocked", "detail": str(status)}
    if status == 404:
        return {"status": "no-price", "detail": "404"}
    if status != 200:
        return {"status": "blocked", "detail": f"http {status}"}
    return extract(page, url, final, product)


def apply_reading(product, reading, stamp, day):
    product["price_checked"] = stamp
    product["checked"] = day
    product["price_status"] = reading.get("status")
    feed = product.get("feed") if isinstance(product.get("feed"), dict) else {}
    feed["price"] = None
    feed["currency"] = None
    if isinstance(feed.get("url"), str) and (links.is_tracking_url(feed["url"]) or links.is_banned_url(feed["url"])):
        feed["url"] = None
    product["feed"] = feed
    if reading.get("status") == "shown":
        product["price"] = reading["price"]
        product["compare_at"] = reading.get("compare_at")
        product["currency"] = reading["currency"]
        product["in_stock"] = reading.get("in_stock")
        product["price_source"] = "merchant product page"
    else:
        product["price"] = None
        product["compare_at"] = None
        product["in_stock"] = None
        product["price_source"] = None


def main():
    dry = "--dry-run" in sys.argv
    if links.safe_request_url("https://www.awin1.com/cread.php?awinmid=1&awinaffid=1") is not None:
        raise SystemExit("refresh script was willing to request an awin url")
    if links.safe_request_url("https://www.anrdoezrs.net/click-1-2") is not None:
        raise SystemExit("refresh script was willing to request a CJ click url")
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    stamp = now_stamp()
    day = eastern_day(stamp)
    products = data["products"]
    results = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(read_product, product): product["id"] for product in products}
        for future in as_completed(futures):
            product_id = futures[future]
            results[product_id] = future.result()
    counts = {}
    shown = 0
    for product in products:
        reading = results[product["id"]]
        counts[reading["status"]] = counts.get(reading["status"], 0) + 1
        extra = ""
        if reading.get("price") is not None:
            shown += 1
            extra = f" price={reading['price']} {reading.get('currency')}"
            if reading.get("compare_at"):
                extra += f" compare={reading['compare_at']}"
        print(f"{reading['status']:10} {product['id']}{extra} ({reading.get('detail')})")
        if not dry:
            apply_reading(product, reading, stamp, day)
    without = len(products) - shown
    print(f"counts {counts}")
    print(f"repriced {shown} without_price {without}")
    if dry:
        print("dry-run; data/catalog.json not written")
        return
    data["price_checked"] = stamp
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(data.get("content_updated") or "")):
        data["content_updated"] = CONTENT_UPDATED
    data["updated"] = data["content_updated"]
    note = data.setdefault("price_feed", {})
    if isinstance(note, dict):
        note["note"] = (
            "feed.price stays empty unless a CJ product feed is connected. "
            "scripts/refresh_prices.py reads plain merchant product URLs only and stores price "
            "when that page shows a number. A blocked page or a page with no price keeps price null. "
            "Do not invent a price."
        )
    DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {DATA_PATH} checked={stamp}")


if __name__ == "__main__":
    main()
