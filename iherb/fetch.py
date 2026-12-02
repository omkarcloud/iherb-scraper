"""iHerb transport: plain curl_cffi with Chrome's TLS on the calls the
site's own pages make. No browser, no login, no token, no cookie but the
store preference the scraper writes itself.

Egress: one session per thread on the exit config.IHERB_EXIT names
(egress.exit_session): a clean exit pool, a new address per session. The
site's edge challenges some addresses on some calls and lets the next one
in (pod probes and the pool measurements of 2026-12-02 are in the config
notes), so a refused or failed try drops the session and the next try
leaves from a fresh address: of the same pool first, then of
config.IHERB_FALLBACK_EXITS, config.IHERB_TRIES tries in all.

The site (www.iherb.com and a host per country, behind Cloudflare and a bot
manager) is served from four places:

  * PAGES    GET https://<store host>/search?kw=…, /c/<slug>, /deals,
             /new-products, /trial-pricing, /pr/<id>, /catalog/brandsaz
             server-rendered HTML, 1.6 - 2.5 MB each. A list page is 48
             product cards; a product page carries the UPC, the category
             paths and the dates its data call does not.
  * GRAPHQL  POST https://graphql-catalog.app.iherb.com/
             ?country=&currency=&language=&weightPreference=
             products(input: {ids} | {partNumbers}) and brand(code). The
             store is named in the query string. At most 200 products a
             call; the full selection fails on and off from 100 up (HTTP
             200, `errors` saying RESOURCE_EXHAUSTED, the rows null), which
             is read as an upstream error and tried again.
  * CATALOG  https://catalog.app.iherb.com
             POST /{search|category}/v2/<term or slug>/filters (every
             filter with its counts), GET /suggestion/v2,
             GET /recommendations/v2/related, GET /domains/<CC> (a
             country's own host).
  * UGC      https://www.iherb.com/ugc/api
             reviews, the review summary, questions and answers.

What the transport depends on (all measured 2026-12-02):
  * the store: pages and the catalog calls read the country, the currency
    and the language from the `iher-pref1` cookie (sccode, scurcode, lan).
    Without it they answer the store of the address the request leaves
    from. A country other than the US lives on its own host
    (jp.iherb.com, from /domains/JP); asked on www the site redirects there
    and takes the language from Accept-Language instead of the cookie, so
    the country's host is called directly. Every page prints the store it
    answered (COUNTRY_CODE / CURRENCY_CODE in its script) and that is
    checked;
  * the bot manager counts the UGC calls of one address: the 36th in a row
    was refused (HTTP 403, a JSON body with `appId`) and the address stayed
    refused for more than three minutes, while pages and the data call kept
    answering on it. A session therefore sends
    config.IHERB_UGC_CALLS_PER_SESSION of them and takes a new address;
  * Cloudflare answers some addresses a challenge page (HTTP 403,
    cf-mitigated: challenge): a new address is the cure;
  * a discontinued product's page answers HTTP 410 with the full page; an
    unknown product 404, an unknown list page 404;
  * a search for a product code is redirected to that product's page.

The headers are the ones the site's pages send (samples in the research
folder). The pages also send tracing ids of their own (newrelic,
traceparent, x-fp-id): the calls answer the same without them and they are
not sent.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  IherbUpstreamError  transport failure / 5xx / an answer of another store  — retryable
  IherbBlocked        403 / 429 / a challenge or block page                 — retryable
  IherbBadRequest     the site refused a value                              — never retried
  IherbNotFound       unknown product / list page / brand                   — never retried
"""
import os
import re
import sys
import threading
import time
from collections import namedtuple
from urllib.parse import quote, urlencode, urlparse

# Allow direct execution (python iherb/fetch.py): flat imports resolve like
# under the server. Idempotent when imported normally.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import egress
import fastjson
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import memo, pages, sessions
from iherb import queries
from iherb.refs import CATALOG_API, DEFAULT_COUNTRY, GRAPHQL_API, SITE

IMPERSONATE = "chrome"
PAGE_TIMEOUT = 40       # a page is up to 2.5 MB; 2 - 4 s through the exit
API_TIMEOUT = 25        # the JSON calls answer in 0.5 - 2 s; a large batch of products in 5 - 10 s

LIST_PAGE_SIZE = 48     # cards on a list page (noi=24 halves it; 96 and 192 are ignored)
REVIEWS_PAGE_SIZE = 20  # the review list serves at most 20 a call
MAX_REVIEW_PAGES = 500  # page 501 answers HTTP 400
MAX_QUESTIONS_LIMIT = 100
HOST_TTL = 30 * 24 * 3600   # a country's host does not move

PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,"
               "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}
# The data call and the catalog's JSON calls (origin and referer are the store's host).
JSON_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}
# The catalog's plain GETs (related products, a country's hosts).
AJAX_HEADERS = {
    "accept": "*/*",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "x-ajax": "1",
}
UGC_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

BLOCK_MARKERS = ("PXVtidNbtC", "px-captcha", "Access to this page has been denied")
_STORE_RE = re.compile(r'var COUNTRY_CODE = "([A-Z]{2})";\s*var LANGUAGE_CODE = "([A-Za-z-]+)";\s*'
                       r'var CURRENCY_CODE = "([A-Z]{3})"')

# The store a call is answered for.
Store = namedtuple("Store", "country currency language")


class IherbUpstreamError(UpstreamError):
    """Transport failure, 5xx, or an answer that is not what was asked for — retryable."""


class IherbBlocked(IherbUpstreamError, Blocked):
    """403 / 429, a Cloudflare challenge or the bot manager's block — retried on a new address."""


class IherbBadRequest(BadRequest):
    """The site refused a value (an unknown country, a page past its limit) — never retried."""


class IherbNotFound(NotFound):
    """No such product, list page or brand — never retried."""


# ---- sessions ----------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads) with the exit it rides and the count of UGC calls it has
# sent. Nothing here is expensive to make: a new session is a new address
# of the exit.
_local = threading.local()


def exit_ladder():
    """The exit of each try of a call: the knob, then the fallbacks, the last one repeated."""
    ladder = (config.IHERB_EXIT,) + tuple(config.IHERB_FALLBACK_EXITS or ())
    return [ladder[min(n, len(ladder) - 1)] for n in range(max(1, config.IHERB_TRIES))]


def _new_session():
    _local.ugc_calls = 0
    _local.session_exit = getattr(_local, "exit_name", None) or config.IHERB_EXIT
    return egress.exit_session(_local.session_exit, impersonate=IMPERSONATE)


def _session():
    wanted = getattr(_local, "exit_name", None) or config.IHERB_EXIT
    if getattr(_local, "session", None) is not None and getattr(_local, "session_exit", wanted) != wanted:
        _drop_session()         # the last call ended on a fallback exit: back to the knob
    return sessions.thread_session(_local, _new_session)


def _drop_session():
    """Close the thread's session so the next call leaves from a fresh address."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() with up to config.IHERB_TRIES tries, each on a new address: the
    knob's exit first, then config.IHERB_FALLBACK_EXITS, one per try. A
    refusal belongs to the address and answers in a fraction of a second,
    so the pause between tries is short (config.IHERB_RETRY_BACKOFF). Only
    IherbUpstreamError (Blocked included) is retried; NotFound and
    BadRequest surface at once."""
    ladder = exit_ladder()
    last = None
    try:
        for attempt, exit_name in enumerate(ladder):
            _local.exit_name = exit_name
            try:
                return fn()
            except IherbUpstreamError as e:
                last = e
                print(f"iherb: try {attempt + 1} of {len(ladder)} on the {exit_name} exit failed: {e}")
                _drop_session()
                if attempt + 1 < len(ladder):
                    time.sleep(config.IHERB_RETRY_BACKOFF * (attempt + 1))
        raise last
    finally:
        _local.exit_name = None


# ---- the store ---------------------------------------------------------------------------

def store_cookie(store):
    """The preference cookie the site's own "Site preferences" box writes.
    wp is the unit system: 1 imperial (the US store), 2 metric."""
    units = "1" if store.country == DEFAULT_COUNTRY else "2"
    return {"iher-pref1": (f"storeid=0&sccode={store.country}&lan={store.language}&scurcode={store.currency}"
                           f"&wp={units}&lchg=1&ifv=1")}


def _graphql_url(store):
    units = "pounds" if store.country == DEFAULT_COUNTRY else "kilograms"
    return GRAPHQL_API + "?" + urlencode({"country": store.country, "currency": store.currency,
                                          "language": store.language, "weightPreference": units})


_hosts = {}
_hosts_lock = threading.Lock()


def store_host(country):
    """The host a country's store is served from ("https://jp.iherb.com");
    www for the US. A country the site has no store for -> IherbBadRequest."""
    if country == DEFAULT_COUNTRY:
        return SITE
    return memo.expiring(_hosts, _hosts_lock, country, HOST_TTL, lambda: _fetch_host(country))


def _fetch_host(country):
    def once():
        resp = _send("GET", f"{CATALOG_API}/domains/{country}", _from_site(AJAX_HEADERS, SITE),
                     label=f"hosts of {country}")
        if resp.status_code == 400:
            raise IherbBadRequest(f"country: iHerb has no store for {country}.")
        payload = _json(resp, f"hosts of {country}")
        host = payload.get("catalog") if isinstance(payload, dict) else None
        if not isinstance(host, str) or not urlparse(host).hostname:
            raise IherbUpstreamError(f"no store host for {country}: {str(payload)[:120]!r}")
        return host.rstrip("/")
    return _retrying(once)


def _from_site(headers, host):
    return {**headers, "origin": host, "referer": host + "/"}


# ---- one request -------------------------------------------------------------------------

def _send(method, url, headers, cookies=None, body=None, timeout=API_TIMEOUT, label=""):
    """One request on the thread's session. The session's own cookie jar is
    emptied first: what the site sets (its preference of the address's
    country among them) must not answer for the store this call names."""
    sess = _session()
    try:
        sess.cookies.clear()
        if method == "GET":
            return sess.get(url, headers=headers, cookies=cookies, timeout=timeout)
        return sess.post(url, data=fastjson.dumps(body), headers=headers, cookies=cookies, timeout=timeout)
    except Exception as e:
        raise IherbUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")


def _refusal(resp, label):
    """Raise for a challenge, a block or a server error; return the body text otherwise."""
    status = resp.status_code
    text = resp.text or ""
    if pages.is_challenged(status, resp.headers, text):
        raise IherbBlocked(f"challenge page (HTTP {status}) for {label}")
    if status in (401, 403, 429) or (status >= 400 and any(marker in text[:4000] for marker in BLOCK_MARKERS)):
        raise IherbBlocked(f"HTTP {status} for {label}")
    if status >= 500:
        raise IherbUpstreamError(f"HTTP {status} for {label}")
    return text


def _json(resp, label):
    """The decoded JSON body of an answer that was let in."""
    text = _refusal(resp, label)
    try:
        return fastjson.loads(text)
    except Exception:
        raise IherbUpstreamError(f"non-JSON answer (HTTP {resp.status_code}) for {label}: {text[:120]!r}")


def page_store(text):
    """The store a page says it answered: Store(country, currency, language), or None."""
    match = _STORE_RE.search(text)
    return Store(match.group(1), match.group(3), match.group(2)) if match else None


def _get_page(path, store, label, gone_is_a_page=False):
    """One HTML page of the store -> (text, the path it ended on)."""
    host = store_host(store.country)

    def once():
        resp = _send("GET", host + path, PAGE_HEADERS, cookies=store_cookie(store), timeout=PAGE_TIMEOUT,
                     label=label)
        text = _refusal(resp, label)
        status = resp.status_code
        if status == 404:
            raise IherbNotFound(f"{label} not found")
        if status == 400:
            raise IherbBadRequest(f"the site refused {label}")
        if status != 200 and not (status == 410 and gone_is_a_page):
            raise IherbUpstreamError(f"HTTP {status} for {label}")
        answered = page_store(text)
        if answered is None:
            raise IherbUpstreamError(f"{label}: not a store page: {pages.page_title(text)[:80]!r}")
        if (answered.country, answered.currency) != (store.country, store.currency):
            raise IherbUpstreamError(f"{label}: answered for {answered.country}/{answered.currency}, "
                                     f"asked {store.country}/{store.currency}")
        return text, urlparse(str(resp.url)).path
    return _retrying(once)


# ---- pages -------------------------------------------------------------------------------

def fetch_list(path, params, store):
    """A list page (/search, /c/<slug>, /deals, ...) with its query params
    -> (HTML, the path the site answered on). A search for a product code
    ends on that product's page (/pr/...), which answers 410 for a
    discontinued product. A slug with a letter outside ASCII
    (/c/café-bustelo) is sent percent-encoded, as the site's own links are."""
    query = urlencode([(k, v) for k, v in params if v is not None])
    return _get_page(quote(path) + ("?" + query if query else ""), store, f"list page {path}", gone_is_a_page=True)


def fetch_product_page(product_id, store):
    """A product's page HTML by id (the site redirects the bare id to the
    full link). A discontinued product's page answers 410 and is returned
    like any other."""
    return _get_page(f"/pr/{product_id}", store, f"product {product_id}", gone_is_a_page=True)[0]


def fetch_brands_page(store):
    """/catalog/brandsaz: every brand, and the category menu every page carries."""
    return _get_page("/catalog/brandsaz", store, "the brands page")[0]


# ---- the data call -----------------------------------------------------------------------

def _graphql(query, variables, store, label):
    """One GraphQL operation -> its `data`. An answer with `errors` is an
    upstream error (a too-large batch answers HTTP 200 with null rows)."""
    host = store_host(store.country)

    def once():
        resp = _send("POST", _graphql_url(store), _from_site(JSON_HEADERS, host),
                     body={"query": query, "variables": variables}, label=label)
        payload = _json(resp, label)
        if not isinstance(payload, dict):
            raise IherbUpstreamError(f"unexpected payload for {label}: {str(payload)[:120]!r}")
        errors = payload.get("errors")
        if errors:
            message = str((errors[0] or {}).get("message") if isinstance(errors[0], dict) else errors[0])[:160]
            raise IherbUpstreamError(f"{label}: the data call answered an error: {message}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise IherbUpstreamError(f"{label}: no data (HTTP {resp.status_code})")
        return data
    return _retrying(once)


def fetch_products(store, ids=None, codes=None, query=queries.PRODUCTS):
    """Products by id or by product code (one of the two) -> the rows in the
    order asked, None for one the site does not have."""
    if ids:
        variables, label = {"ids": list(ids), "codes": None}, f"products {list(ids)[:3]}"
    else:
        variables, label = {"ids": None, "codes": list(codes)}, f"products {list(codes)[:3]}"
    rows = _graphql(query, variables, store, label).get("products")
    if not isinstance(rows, list):
        raise IherbUpstreamError(f"{label}: no product list")
    return rows


def fetch_brand(code, store):
    """A brand's record by its 3-letter code; IherbNotFound for an unknown code."""
    brand = _graphql(queries.BRAND, {"code": code}, store, f"brand {code}").get("brand")
    if not isinstance(brand, dict):
        raise IherbNotFound(f"brand {code} not found")
    return brand


# ---- the catalog's JSON calls --------------------------------------------------------------

def _catalog(method, path, store, label, body=None, headers=JSON_HEADERS):
    host = store_host(store.country)

    def once():
        resp = _send(method, CATALOG_API + path, _from_site(headers, host), cookies=store_cookie(store),
                     body=body, label=label)
        if resp.status_code == 404:
            _refusal(resp, label)
            raise IherbNotFound(f"{label} not found")
        if resp.status_code == 400:
            _refusal(resp, label)
            raise IherbBadRequest(f"the site refused {label}")
        return _json(resp, label)
    return _retrying(once)


def filters_body(selection=None):
    """The body of a filters call, as the page builds it from its link."""
    body = {"categoryIds": [], "healthTopicIds": [], "attributeValueIds": [], "brandCodes": [], "priceRanges": [],
            "ratings": [], "weights": [], "specials": "", "sort": None, "showShippingSaver": False,
            "showITested": False, "searchWithinKeyWord": "", "programs": [], "rawKeyword": None,
            "refererLocation": None, "showOnlyAvailable": False, "useCategoryHierarchy": True}
    body.update(selection or {})
    return body


def fetch_search_filters(term, selection, store):
    """Every filter of a search, with the counts under `selection`."""
    return _catalog("POST", f"/search/v2/{quote(term, safe='')}/filters", store, "search filters",
                    body=filters_body(selection))


def fetch_list_filters(slug, selection, store):
    """Every filter of a category, health topic or brand page. Unknown slug -> IherbNotFound."""
    return _catalog("POST", f"/category/v2/{quote(slug, safe='')}/filters", store, f"category {slug}",
                    body=filters_body(selection))


def fetch_suggestions(term, store):
    """The search box's suggestions: keywords and products."""
    return _catalog("GET", "/suggestion/v2?" + urlencode({"kw": term}), store, "suggestions")


def fetch_related(product_id, store):
    """The product page's "related products" strip."""
    query = urlencode({"productId": product_id, "page": 1, "recType": "Related"})
    return _catalog("GET", "/recommendations/v2/related?" + query, store, f"related to {product_id}",
                    headers=AJAX_HEADERS)


# ---- reviews and questions ---------------------------------------------------------------

def _ugc(path, params, label, missing=None):
    """One UGC call -> its JSON. `missing` is returned for a 404 (a product
    without that record) instead of raising."""
    url = f"{SITE}/ugc/api/{path}"
    if params:
        url += "?" + urlencode(params)

    def once():
        _session()
        if _local.ugc_calls >= config.IHERB_UGC_CALLS_PER_SESSION:
            _drop_session()
            _session()
        _local.ugc_calls += 1
        resp = _send("GET", url, {**UGC_HEADERS, "referer": SITE + "/"}, label=label)
        if resp.status_code == 404:
            _refusal(resp, label)
            if missing is not None:
                return missing
            raise IherbNotFound(f"{label} not found")
        if resp.status_code == 400:
            _refusal(resp, label)
            raise IherbBadRequest(f"the site refused {label}")
        return _json(resp, label)
    return _retrying(once)


def fetch_reviews(product_id, page, sort_id, rating=None, language=None, country=None, translated=False,
                  with_images=False, text=None):
    """One page of a product's reviews (20). Every country and language
    unless one is named; `translated` adds the reviews the site has
    translated into `language`."""
    params = [("pid", product_id), ("page", page), ("sortId", sort_id), ("cc", country or ""),
              ("lc", language or "")]
    if rating:
        params.append(("ratings", rating * 10))
    params += [("textToSearch", text or ""), ("limit", REVIEWS_PAGE_SIZE),
               ("withImagesOnly", "true" if with_images else "false"),
               ("isShowTranslated", "true" if translated else "false"), ("withoutDefaultTitle", "true"),
               ("withCountryReview", "false")]
    return _ugc("review/v2/search", params, f"reviews of {product_id}")


def fetch_review_summary(product_id, language):
    """The star histogram and the review count per language; None for a product the review service does not have."""
    return _ugc(f"product/{product_id}/review/summary/v2", [("languageCode", language)],
                f"review summary of {product_id}", missing={}) or None


def fetch_review_digest(product_id, language):
    """The site's written summary of the reviews; None when it has none (HTTP 404)."""
    return _ugc(f"product/{product_id}/review/summarization", [("languageCode", language)],
                f"review digest of {product_id}", missing={}) or None


def fetch_review_tags(product_id, language, count=10):
    """The highlight tags the site shows above the reviews."""
    return _ugc(f"tag/ai/{product_id}", [("lc", language), ("count", count)], f"review tags of {product_id}",
                missing={}) or None


def fetch_questions(product_id, page, limit, sort_id, topic=None, language=None, text=None):
    """One page of a product's questions, each with its first answer."""
    params = [("limit", limit), ("textToSearch", text or ""), ("sortId", sort_id),
              ("cid", topic if topic is not None else ""), ("npt", page), ("languageCode", language or "")]
    return _ugc(f"product/{product_id}/question/search", params, f"questions of {product_id}")


def fetch_answers(product_id, question_id, page, limit, sort_id):
    """One page of the answers to a question."""
    return _ugc(f"product/{product_id}/question/v2/{question_id}/answer",
                [("limit", limit), ("sortId", sort_id), ("npt", page)], f"answers to {question_id}")
