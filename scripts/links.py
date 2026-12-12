#!/usr/bin/env python3
"""Outbound link rules for LuggageDealsDaily.

Shopper ids use {pagetype}-{slug}-{placement}. A sid is appended only to a
Commission Junction click URL. Plain merchant pages stay plain: no sid query
and no tracking host.

Scripts may check a URL as text. They must not request a tracking URL.
"""
import re
import urllib.parse

TRACKING_DOMAINS = (
    "anrdoezrs.net",
    "jdoqocy.com",
    "tkqlhce.com",
    "dpbolvw.net",
    "kqzyfj.com",
    "emjcd.com",
    "awin1.com",
    "linksynergy.com",
    "click.linksynergy.com",
)
BANNED_HOSTS = (
    "amazon.com",
    "amazon.co.uk",
    "ebay.com",
    "walmart.com",
    "nordstromrack.com",
    "sephora.com",
)
_CJ_CLICK = re.compile(r"/click-\d+-\d+")
_SID = re.compile(r"^[a-z0-9][a-z0-9\-_]{0,63}$")


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def host_is(host, domain):
    host = (host or "").lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def is_tracking_host(host):
    return any(host_is(host, domain) for domain in TRACKING_DOMAINS)


def is_tracking_url(url):
    if not isinstance(url, str) or not url:
        return False
    if is_tracking_host(host_of(url)):
        return True
    low = url.lower()
    return any(domain in low for domain in TRACKING_DOMAINS)


def is_banned_url(url):
    host = host_of(url)
    if any(host_is(host, domain) for domain in BANNED_HOSTS):
        return True
    low = (url or "").lower()
    return any(domain in low for domain in BANNED_HOSTS)


def safe_request_url(url):
    """A URL scripts may GET. Never an affiliate tracking or banned retail URL."""
    if not isinstance(url, str) or not url:
        return None
    if is_tracking_url(url) or is_banned_url(url):
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    path = parsed.path or "/"
    for prefix in ("/go/", "/out/", "/redirect/", "/r/"):
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return None
    return url


def sid_part(value):
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-_]+", "-", (value or "").lower())).strip("-")


def make_sid(pagetype, slug, placement, product=""):
    """{pagetype}-{slug}-{placement}, charset [a-z0-9-_], at most 64 characters.

    A hub link can pass the product id. It is placed in front of the page slug
    so a sid that does not fit keeps the product and cuts the page slug.
    Deal pages already use the product id as the page slug.
    The placement is never the part that is cut.
    """
    typ = sid_part(pagetype) or "site"
    page = sid_part(slug)
    place = sid_part(placement) or "link"
    extra = "" if typ == "deal" else sid_part(product)
    slug_bit = "-".join(part for part in (extra, page) if part)
    sid = "-".join(part for part in (typ, slug_bit, place) if part)
    if len(sid) <= 64 and _SID.match(sid):
        return sid
    budget = 64 - len(typ) - len(place) - 2
    cut = ""
    if slug_bit and budget >= 1:
        cut = slug_bit[:budget].rstrip("-")
        if len(slug_bit) > budget and "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        cut = cut.strip("-")
    sid = "-".join(part for part in (typ, cut, place) if part)
    sid = sid[:64].strip("-")
    if not _SID.match(sid):
        raise ValueError(f"sid is not usable: {sid!r}")
    return sid


def add_sid(url, sid):
    """Put sid on a CJ click URL. Leave every other query parameter byte-for-byte."""
    if not _SID.match(sid or ""):
        raise ValueError(f"refusing sid {sid!r}")
    sid_q = urllib.parse.quote(sid, safe="-_")
    frag = ""
    if "#" in url:
        url, frag = url.split("#", 1)
        frag = "#" + frag
    if "?" not in url:
        return url + "?sid=" + sid_q + frag
    base, query = url.split("?", 1)
    parts = [part for part in query.split("&") if part and not part.startswith("sid=")]
    extra = ("&" + "&".join(parts)) if parts else ""
    return base + "?sid=" + sid_q + extra + frag


_AWIN_CLICK = re.compile(
    r"^https://www\.awin1\.com/cread\.php\?awinmid=\d+&awinaffid=\d+$"
)


def awin_deep_link(click_url, merchant_url):
    """Text-only Awin deep link. Does not request the click host.

    Shape: https://www.awin1.com/cread.php?awinmid=ID&awinaffid=ID&ued=<encoded product URL>
    """
    if not click_url:
        return None
    if not isinstance(click_url, str) or not _AWIN_CLICK.match(click_url):
        raise ValueError("awin click url is not a https cread.php awinmid and awinaffid link")
    if is_tracking_url(merchant_url) or is_banned_url(merchant_url):
        raise ValueError("merchant url is not a plain product page")
    parsed = urllib.parse.urlparse(merchant_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("merchant url is not https")
    if not (parsed.path or "").startswith("/products/"):
        raise ValueError("awin deep link needs a product path")
    return click_url + "&ued=" + urllib.parse.quote(merchant_url, safe="")


def is_awin_deeplink(url):
    """True when the text is a cread.php deep link. Does not request it."""
    if not isinstance(url, str) or not url.startswith("https://www.awin1.com/cread.php?"):
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.hostname != "www.awin1.com" or parsed.path != "/cread.php" or parsed.fragment:
        return False
    # Keep the raw ued value. parse_qsl would decode it and hide a bad encoding.
    pairs = []
    for part in (parsed.query or "").split("&"):
        if "=" not in part:
            return False
        key, value = part.split("=", 1)
        pairs.append((key, value))
    if [key for key, _ in pairs] != ["awinmid", "awinaffid", "ued"]:
        return False
    mid, aff, ued = (value for _, value in pairs)
    if not mid.isdigit() or not aff.isdigit() or not ued:
        return False
    merchant = urllib.parse.unquote(ued)
    if urllib.parse.quote(merchant, safe="") != ued:
        return False
    if is_tracking_url(merchant) or is_banned_url(merchant):
        return False
    merchant_parsed = urllib.parse.urlparse(merchant)
    if merchant_parsed.scheme != "https" or not merchant_parsed.hostname:
        return False
    return (merchant_parsed.path or "").startswith("/products/")


def cj_deep_link(click_url, merchant_url, sid):
    """Text-only CJ deep link. Does not request the click host."""
    if not click_url:
        return None
    if not is_tracking_url(click_url):
        raise ValueError("cj_click_url is not a CJ click host")
    parsed = urllib.parse.urlparse(click_url)
    if parsed.scheme != "https" or not _CJ_CLICK.search(parsed.path or ""):
        raise ValueError("cj_click_url is not a https CJ /click-id path")
    if is_tracking_url(merchant_url) or is_banned_url(merchant_url):
        raise ValueError("merchant url is not a plain product page")
    base = click_url.split("#", 1)[0]
    linked = add_sid(base, sid)
    path = urllib.parse.urlparse(merchant_url)
    if (path.path or "") in ("", "/") and not path.query:
        return linked
    joiner = "&" if "?" in linked else "?"
    return linked + joiner + "url=" + urllib.parse.quote(merchant_url, safe="")


def outbound_href(product_url, placement_sid, cj_click_url=None, affiliate=False, awin_click_url=None):
    """Href for a button. Plain product URL until a click URL is configured.

    A CJ link gets a sid query. An Awin link uses the cread.php ued form and
    does not add sid. Neither form is requested.
    """
    if not isinstance(product_url, str) or not product_url.startswith("https://"):
        return None
    if is_tracking_url(product_url) or is_banned_url(product_url):
        raise ValueError(f"refusing product url {product_url}")
    if affiliate and cj_click_url and awin_click_url:
        raise ValueError("product has both a CJ and an Awin click url")
    if affiliate and awin_click_url:
        return awin_deep_link(awin_click_url, product_url)
    if affiliate and cj_click_url:
        return cj_deep_link(cj_click_url, product_url, placement_sid)
    return product_url


def rel_for(href):
    if is_tracking_url(href):
        return "nofollow sponsored noopener"
    return "noopener noreferrer"
