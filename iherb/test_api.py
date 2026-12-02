"""Offline tests for the transport's reading of the site's answers
(iherb/fetch.py) and the endpoint logic (iherb/api.py), with the network and
the cache replaced by fakes (the answers are the fixtures).

    python -m pytest iherb/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from iherb import api, fetch, parsers, queries, refs  # noqa: E402
from iherb.fetch import Store  # noqa: E402
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
US = Store("US", "USD", "en-US")
JP = Store("JP", "JPY", "ja-JP")
STORE = {"country": "US", "currency": "USD", "language": "en-US"}


def raw(name):
    path = os.path.join(FX, name)
    if name.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return f.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def fixture(name):
    return json.loads(raw(name))


# ---- the transport -------------------------------------------------------------------

class Answer:
    def __init__(self, status=200, body="", headers=None, url=None):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.headers = headers or {}
        self.url = url


class Jar:
    def __init__(self):
        self.cleared = 0

    def clear(self):
        self.cleared += 1


class Wire:
    """A session whose answers are queued; it records what was sent."""

    def __init__(self, monkeypatch, *answers):
        self.answers = list(answers)
        self.sent = []
        self.dropped = 0
        self.cookies = Jar()
        monkeypatch.setattr(fetch, "_session", lambda: self)
        monkeypatch.setattr(fetch, "_drop_session", self._drop)
        monkeypatch.setattr(fetch.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(fetch._local, "ugc_calls", 0, raising=False)
        monkeypatch.setattr(fetch, "_hosts", {})

    def _drop(self):
        self.dropped += 1
        fetch._local.ugc_calls = 0

    def _answer(self, method, url, headers, cookies, data):
        self.sent.append({"method": method, "url": url, "headers": headers, "cookies": cookies, "body": data})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if answer.url is None:
            answer.url = url
        return answer

    def get(self, url, headers=None, cookies=None, timeout=None):
        return self._answer("GET", url, headers, cookies, None)

    def post(self, url, data=None, headers=None, cookies=None, timeout=None):
        return self._answer("POST", url, headers, cookies, data)


CHALLENGE = Answer(403, raw("blocked_cloudflare_challenge.html"), {"cf-mitigated": "challenge"})
BOT_BLOCK = Answer(403, raw("blocked_bot_manager.json"), {"content-type": "application/json"})


def test_error_classes_follow_the_shared_taxonomy():
    assert issubclass(fetch.IherbUpstreamError, UpstreamError)
    assert issubclass(fetch.IherbBlocked, Blocked) and issubclass(fetch.IherbBlocked, fetch.IherbUpstreamError)
    assert issubclass(fetch.IherbBadRequest, BadRequest) and issubclass(fetch.IherbNotFound, NotFound)


def test_the_store_cookie_and_the_data_call_link():
    assert fetch.store_cookie(US) == {"iher-pref1": "storeid=0&sccode=US&lan=en-US&scurcode=USD&wp=1&lchg=1&ifv=1"}
    assert "sccode=JP&lan=ja-JP&scurcode=JPY&wp=2" in fetch.store_cookie(JP)["iher-pref1"]
    assert fetch._graphql_url(US) == ("https://graphql-catalog.app.iherb.com/?country=US&currency=USD"
                                      "&language=en-US&weightPreference=pounds")
    assert fetch._graphql_url(JP).endswith("country=JP&currency=JPY&language=ja-JP&weightPreference=kilograms")


def test_a_list_page_is_asked_as_the_page_asks_it(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("search_no_result.html.gz")))
    text, ended = fetch.fetch_list("/search", [("kw", "vitamin c"), ("sr", "4"), ("p", None)], US)
    sent = wire.sent[0]
    assert sent["url"] == "https://www.iherb.com/search?kw=vitamin+c&sr=4" and ended == "/search"
    assert sent["headers"] == fetch.PAGE_HEADERS and sent["headers"]["sec-fetch-mode"] == "navigate"
    assert sent["cookies"] == fetch.store_cookie(US)
    assert wire.cookies.cleared == 1            # what an earlier answer set never rides along
    assert "accept-language" not in sent["headers"]     # the session's own, from its exit


def test_a_search_for_a_product_code_ends_on_the_product_page(monkeypatch):
    Wire(monkeypatch, Answer(200, raw("product_323.html.gz"), url="https://www.iherb.com/pr/now-foods-omega/323"))
    text, ended = fetch.fetch_list("/search", [("kw", "NOW-01652")], US)
    assert ended == "/pr/now-foods-omega/323" and parsers.parse_product_page(text)["id"] == 323


def test_a_search_for_a_discontinued_products_code_ends_on_its_410_page(monkeypatch):
    wire = Wire(monkeypatch, Answer(410, raw("product_3154_discontinued.html.gz"),
                                    url="https://www.iherb.com/pr/garden-of-life-cod-liver-oil/3154"))
    text, ended = fetch.fetch_list("/search", [("kw", "GOL-11136")], US)
    assert ended == "/pr/garden-of-life-cod-liver-oil/3154" and parsers.parse_product_page(text)["id"] == 3154
    assert wire.dropped == 0 and len(wire.sent) == 1


def test_a_slug_with_a_letter_outside_ascii_is_sent_percent_encoded(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("search_no_result.html.gz")))
    fetch.fetch_list("/c/café-bustelo", [("p", 2)], US)
    assert wire.sent[0]["url"] == "https://www.iherb.com/c/caf%C3%A9-bustelo?p=2"


def test_a_challenge_and_a_block_are_retried_on_a_fresh_session(monkeypatch):
    monkeypatch.setattr(config, "IHERB_TRIES", 3)
    wire = Wire(monkeypatch, CHALLENGE, BOT_BLOCK, Answer(200, raw("search_no_result.html.gz")))
    fetch.fetch_list("/search", [("kw", "x")], US)
    assert wire.dropped == 2 and len(wire.sent) == 3
    wire = Wire(monkeypatch, CHALLENGE, CHALLENGE, CHALLENGE)
    with pytest.raises(fetch.IherbBlocked, match="challenge"):
        fetch.fetch_list("/search", [("kw", "x")], US)
    assert wire.dropped == 3


def test_each_try_rides_the_next_exit_of_the_ladder(monkeypatch):
    monkeypatch.setattr(config, "IHERB_EXIT", "datacenter:isp")
    monkeypatch.setattr(config, "IHERB_FALLBACK_EXITS", ("datacenter:isp", "residential:clean-fast"))
    monkeypatch.setattr(config, "IHERB_TRIES", 4)
    assert fetch.exit_ladder() == ["datacenter:isp", "datacenter:isp", "residential:clean-fast", "residential:clean-fast"]
    monkeypatch.setattr(config, "IHERB_FALLBACK_EXITS", ())
    assert fetch.exit_ladder() == ["datacenter:isp"] * 4
    monkeypatch.setattr(config, "IHERB_FALLBACK_EXITS", ("residential:clean-fast",))
    monkeypatch.setattr(fetch.time, "sleep", lambda seconds: None)
    built = []

    class Refused:
        cookies = Jar()

        def get(self, url, **kwargs):
            return Answer(403, raw("blocked_cloudflare_challenge.html"), {"cf-mitigated": "challenge"})

        def close(self):
            pass

    def session(exit_name, impersonate=None):
        built.append(exit_name)
        return Refused()

    monkeypatch.setattr(fetch.egress, "exit_session", session)
    monkeypatch.setattr(fetch._local, "session", None, raising=False)
    with pytest.raises(fetch.IherbBlocked):
        fetch.fetch_list("/search", [("kw", "x")], US)
    assert built == ["datacenter:isp", "residential:clean-fast", "residential:clean-fast", "residential:clean-fast"]
    assert fetch._local.session is None and fetch._local.exit_name is None


def test_transport_failures_and_server_errors_run_out_of_retries(monkeypatch):
    monkeypatch.setattr(config, "IHERB_TRIES", 2)
    wire = Wire(monkeypatch, ConnectionError("reset"), Answer(502, "bad gateway"))
    with pytest.raises(fetch.IherbUpstreamError, match="HTTP 502"):
        fetch.fetch_list("/search", [("kw", "x")], US)
    assert wire.dropped == 2


def test_not_found_pages_are_final(monkeypatch):
    wire = Wire(monkeypatch, Answer(404, raw("product_not_found.html")))
    with pytest.raises(fetch.IherbNotFound, match="product 999999999 not found"):
        fetch.fetch_product_page(999999999, US)
    assert wire.dropped == 0 and len(wire.sent) == 1
    Wire(monkeypatch, Answer(404, raw("list_not_found.html")))
    with pytest.raises(fetch.IherbNotFound):
        fetch.fetch_list("/c/no-such-category-zz", [], US)


def test_a_discontinued_products_page_answers_410_and_is_read(monkeypatch):
    wire = Wire(monkeypatch, Answer(410, raw("product_3154_discontinued.html.gz")))
    text = fetch.fetch_product_page(3154, US)
    assert parsers.parse_product_page(text)["upc"] == "658010111362"
    assert wire.sent[0]["url"] == "https://www.iherb.com/pr/3154"


def test_a_page_of_another_store_is_an_upstream_error(monkeypatch):
    monkeypatch.setattr(config, "IHERB_TRIES", 1)
    Wire(monkeypatch, Answer(200, raw("search_germany_euro.html.gz")))
    with pytest.raises(fetch.IherbUpstreamError, match="answered for DE/EUR, asked US/USD"):
        fetch.fetch_list("/search", [("kw", "x")], US)
    Wire(monkeypatch, Answer(200, "<html><title>hello</title></html>"))
    with pytest.raises(fetch.IherbUpstreamError, match="not a store page"):
        fetch.fetch_list("/search", [("kw", "x")], US)
    assert fetch.page_store(raw("search_germany_euro.html.gz")) == Store("DE", "EUR", "de-DE")


def test_another_countrys_pages_are_asked_on_its_own_host(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("hosts_JP.json")), Answer(200, "<html></html>"))
    monkeypatch.setattr(config, "IHERB_TRIES", 1)
    with pytest.raises(fetch.IherbUpstreamError):       # the fake page is not a store page; the link is what is checked
        fetch.fetch_list("/search", [("kw", "x")], JP)
    assert wire.sent[0]["url"] == "https://catalog.app.iherb.com/domains/JP"
    assert wire.sent[1]["url"] == "https://jp.iherb.com/search?kw=x"
    assert wire.sent[1]["cookies"] == fetch.store_cookie(JP)
    assert fetch.store_host("JP") == "https://jp.iherb.com" and len(wire.sent) == 2      # remembered
    assert fetch.store_host("US") == "https://www.iherb.com"


def test_a_country_without_a_store_is_a_bad_request(monkeypatch):
    wire = Wire(monkeypatch, Answer(400, "Unable to find the country"))
    with pytest.raises(fetch.IherbBadRequest, match="no store for ZZ"):
        fetch.store_host("ZZ")
    assert wire.dropped == 0


def test_the_data_call(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("products_kinds.json")))
    rows = fetch.fetch_products(US, ids=[323, 999999999])
    sent = wire.sent[0]
    assert sent["method"] == "POST" and sent["url"] == fetch._graphql_url(US)
    body = json.loads(sent["body"])
    assert body["variables"] == {"ids": [323, 999999999], "codes": None} and body["query"] == queries.PRODUCTS
    assert sent["headers"]["origin"] == "https://www.iherb.com" and sent["headers"]["referer"] == "https://www.iherb.com/"
    assert sent["headers"]["content-type"] == "application/json" and sent["cookies"] is None
    assert rows[0]["id"] == 323 and rows[-1] is None
    wire = Wire(monkeypatch, Answer(200, raw("products_by_code.json")))
    fetch.fetch_products(US, codes=["NOW01652"], query=queries.PRODUCT_IDS)
    assert json.loads(wire.sent[0]["body"])["variables"] == {"ids": None, "codes": ["NOW01652"]}


def test_a_batch_the_data_call_fails_on_is_retried_not_read_as_unknown_products(monkeypatch):
    monkeypatch.setattr(config, "IHERB_TRIES", 2)
    wire = Wire(monkeypatch, Answer(200, raw("products_batch_error.json")), Answer(200, raw("products_kinds.json")))
    rows = fetch.fetch_products(US, ids=[323])
    assert wire.dropped == 1 and rows[0]["id"] == 323
    Wire(monkeypatch, Answer(200, raw("products_batch_error.json")), Answer(200, raw("products_batch_error.json")))
    with pytest.raises(fetch.IherbUpstreamError, match="RESOURCE_EXHAUSTED"):
        fetch.fetch_products(US, ids=[323])
    Wire(monkeypatch, Answer(200, "<html>"), Answer(200, {"data": None}))
    with pytest.raises(fetch.IherbUpstreamError, match="no data"):
        fetch.fetch_products(US, ids=[323])


def test_an_unknown_brand_is_not_found(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("brand_not_found.json")))
    with pytest.raises(fetch.IherbNotFound, match="brand ZZZ not found"):
        fetch.fetch_brand("ZZZ", US)
    assert wire.dropped == 0
    Wire(monkeypatch, Answer(200, raw("brand_NOW.json")))
    assert fetch.fetch_brand("NOW", US)["name"] == "NOW Foods"


def test_the_catalog_calls(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("filters_search_vitamin_c.json")),
                Answer(404, raw("filters_category_not_found.json")), Answer(200, raw("suggestions_vitam.json")),
                Answer(200, raw("related_323.json")))
    fetch.fetch_search_filters("vitamin c", {"brandCodes": ["NOW"]}, US)
    sent = wire.sent[0]
    assert sent["url"] == "https://catalog.app.iherb.com/search/v2/vitamin%20c/filters" and sent["method"] == "POST"
    body = json.loads(sent["body"])
    assert body["brandCodes"] == ["NOW"] and body["useCategoryHierarchy"] is True and body["categoryIds"] == []
    assert sent["cookies"] == fetch.store_cookie(US)
    with pytest.raises(fetch.IherbNotFound):
        fetch.fetch_list_filters("no-such-category-zz", None, US)
    fetch.fetch_suggestions("vitam", US)
    assert wire.sent[2]["url"] == "https://catalog.app.iherb.com/suggestion/v2?kw=vitam"
    fetch.fetch_related(323, US)
    assert wire.sent[3]["url"].endswith("/recommendations/v2/related?productId=323&page=1&recType=Related")
    assert wire.sent[3]["headers"]["x-ajax"] == "1"


def test_the_reviews_call(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("reviews_323.json")), Answer(200, raw("reviews_none.json")))
    fetch.fetch_reviews(323, 1, 6)
    assert wire.sent[0]["url"] == (
        "https://www.iherb.com/ugc/api/review/v2/search?pid=323&page=1&sortId=6&cc=&lc=&textToSearch=&limit=20"
        "&withImagesOnly=false&isShowTranslated=false&withoutDefaultTitle=true&withCountryReview=false")
    assert wire.sent[0]["headers"]["sec-fetch-site"] == "same-origin" and wire.sent[0]["cookies"] is None
    fetch.fetch_reviews(323, 3, 2, rating=1, language="ru-RU", country="KZ", translated=True, with_images=True,
                        text="fishy taste")
    assert wire.sent[1]["url"].endswith(
        "pid=323&page=3&sortId=2&cc=KZ&lc=ru-RU&ratings=10&textToSearch=fishy+taste&limit=20&withImagesOnly=true"
        "&isShowTranslated=true&withoutDefaultTitle=true&withCountryReview=false")


def test_a_session_sends_only_so_many_review_calls(monkeypatch):
    monkeypatch.setattr(config, "IHERB_UGC_CALLS_PER_SESSION", 3)
    wire = Wire(monkeypatch, *[Answer(200, raw("reviews_none.json")) for _ in range(7)])
    for _ in range(7):
        fetch.fetch_reviews(323, 1, 6)
    assert wire.dropped == 2            # after the 3rd and the 6th call


def test_review_records_a_product_does_not_have_are_none(monkeypatch):
    Wire(monkeypatch, Answer(404, raw("review_summary_not_found.json")), Answer(404, raw("review_digest_none.json")),
         Answer(200, raw("review_summary_323.json")))
    assert fetch.fetch_review_summary(999999999, "en-US") is None
    assert fetch.fetch_review_digest(163198, "en-US") is None
    assert fetch.fetch_review_summary(323, "en-US")["rating"]["count"] == 86187


def test_a_refused_review_page_is_a_bad_request(monkeypatch):
    wire = Wire(monkeypatch, Answer(400, '{"type":"https://tools.ietf.org/html/rfc9110","title":"Bad Request","status":400}'))
    with pytest.raises(fetch.IherbBadRequest):
        fetch.fetch_reviews(323, 501, 6)
    assert wire.dropped == 0
    monkeypatch.setattr(config, "IHERB_TRIES", 1)
    Wire(monkeypatch, BOT_BLOCK)
    with pytest.raises(fetch.IherbBlocked):
        fetch.fetch_reviews(323, 1, 6)


def test_questions_and_answers_calls(monkeypatch):
    wire = Wire(monkeypatch, Answer(200, raw("questions_323.json")), Answer(200, raw("answers_5a7737a8.json")))
    fetch.fetch_questions(323, 2, 10, 5, topic=3, language="en-US", text="mercury")
    assert wire.sent[0]["url"] == ("https://www.iherb.com/ugc/api/product/323/question/search?limit=10"
                                   "&textToSearch=mercury&sortId=5&cid=3&npt=2&languageCode=en-US")
    fetch.fetch_answers(323, "5a7737a8-4e1f-4d44-bc48-9c49db8276a4", 1, 20, 4)
    assert wire.sent[1]["url"] == ("https://www.iherb.com/ugc/api/product/323/question/v2/"
                                   "5a7737a8-4e1f-4d44-bc48-9c49db8276a4/answer?limit=20&sortId=4&npt=1")


def test_every_selection_names_what_the_parser_reads():
    """A field the parser reads and the query does not name comes back null for good."""
    for field in ("formattedPartNumber", "productName", "brandLogoUrl", "supplementFacts", "suggestedUse",
                  "expirationDate", "backInStockDate", "averageRating", "pricePerUnit", "isInCartDiscount",
                  "publicPCode", "autoApplyPromo", "manualPromo", "bogo", "byCategory", "visibility",
                  "productGroupingValues", "certificateUrls", "productFlags", "attributeTags", "iherbChoice", "seo"):
        assert field in queries.PRODUCTS, field
    assert "warehouses" not in queries.PRODUCTS         # the stock of each warehouse is never asked for
    assert "categories" in queries.BRAND and "partNumbers" in queries.PRODUCT_IDS


# ---- the endpoints -----------------------------------------------------------------------

class Site:
    """The fetch layer replaced by the fixtures, the cache by a dict."""

    def __init__(self, monkeypatch):
        self.calls = []
        self.store = {}
        monkeypatch.setattr(api, "cached_call", self.cache)
        monkeypatch.setattr(fetch, "store_host", lambda country: refs.SITE)
        for name in ("fetch_list", "fetch_product_page", "fetch_products", "fetch_brand", "fetch_brands_page",
                     "fetch_search_filters", "fetch_list_filters", "fetch_suggestions", "fetch_related",
                     "fetch_reviews", "fetch_review_summary", "fetch_review_digest", "fetch_review_tags",
                     "fetch_questions", "fetch_answers"):
            monkeypatch.setattr(fetch, name, self._recorded(name))
        for switch in ("IHERB_RETURN_STOCK_QUANTITY", "IHERB_RETURN_EXPIRY_DATE", "IHERB_RETURN_IN_CART_PRICE"):
            monkeypatch.setattr(config, switch, False)
        self.list_page = ("search_vitamin_c.html.gz", "/search")
        self.kinds = fixture("products_kinds.json")["data"]["products"]

    def cache(self, namespace, data, fn, ttl, **kwargs):
        key = (namespace, json.dumps(data, sort_keys=True, default=str))
        if key not in self.store:
            self.store[key] = fn(**data)
        return self.store[key]

    def _recorded(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return getattr(self, name)(*args, **kwargs)
        return call

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)

    def last(self, name):
        return next(call for call in reversed(self.calls) if call[0] == name)

    # the site
    def fetch_list(self, path, params, store):
        if path == "/c/no-such-category-zz":
            raise fetch.IherbNotFound("list page not found")
        return raw(self.list_page[0]), self.list_page[1]

    def fetch_product_page(self, product_id, store):
        if product_id == 999999999:
            raise fetch.IherbNotFound("product not found")
        return raw("product_323.html.gz")

    def fetch_products(self, store, ids=None, codes=None, query=None):
        by_id = {row["id"]: row for row in self.kinds if row}
        by_code = {row["partNumber"]: row for row in self.kinds if row}
        return [by_id.get(i) for i in ids] if ids else [by_code.get(c) for c in codes]

    def fetch_brand(self, code, store):
        if code != "NOW":
            raise fetch.IherbNotFound(f"brand {code} not found")
        return fixture("brand_NOW.json")["data"]["brand"]

    def fetch_brands_page(self, store):
        return raw("brands_az.html.gz")

    def fetch_search_filters(self, term, selection, store):
        return fixture("filters_search_no_result.json" if term == "qqzzxxkkww" else "filters_search_vitamin_c.json")

    def fetch_list_filters(self, slug, selection, store):
        if slug == "no-such-category-zz":
            raise fetch.IherbNotFound("category not found")
        return fixture("filters_brand_now_foods.json" if slug == "now-foods" else "filters_category_vitamins.json")

    def fetch_suggestions(self, term, store):
        return fixture("suggestions_vitam.json")

    def fetch_related(self, product_id, store):
        return fixture("related_323.json") if product_id == 323 else {"total": 0, "products": []}

    def fetch_reviews(self, product_id, page, sort_id, **filters):
        return fixture("reviews_323.json") if product_id == 323 else fixture("reviews_none.json")

    def fetch_review_summary(self, product_id, language):
        return None if product_id == 999999999 else fixture("review_summary_323.json")

    def fetch_review_digest(self, product_id, language):
        return fixture("review_digest_323.json") if product_id == 323 else None

    def fetch_review_tags(self, product_id, language):
        return fixture("review_tags_323.json") if product_id == 323 else None

    def fetch_questions(self, product_id, page, limit, sort_id, **filters):
        return fixture("questions_323.json") if product_id == 323 and page == 1 else fixture("questions_none.json")

    def fetch_answers(self, product_id, question_id, page, limit, sort_id):
        if question_id.startswith("5a7737a8") and page == 1:
            return fixture("answers_5a7737a8.json")
        return fixture("answers_unknown_question.json")


@pytest.fixture
def site(monkeypatch):
    return Site(monkeypatch)


def load(schema, **query):
    from iherb import schemas
    return getattr(schemas, schema)().load({k: str(v) for k, v in query.items()})


def test_search(site):
    out = api.products_search(**load("SearchSchema", query="vitamin c"))
    assert out["query"] == "vitamin c" and out["store"] == STORE and out["filters"] == {}
    assert len(out["products"]) == 48
    assert out["pagination"] == {"page": 1, "items_per_page": 48, "total_pages": 343, "total_count": 16436}
    assert site.last("fetch_list")[1][:2] == ("/search", [("kw", "vitamin c")])
    api.products_search(**load("SearchSchema", query="vitamin c"))
    assert site.count("fetch_list") == 1                # the second call is the cache's


def test_search_sends_every_filter_in_the_pages_own_names(site):
    out = api.products_search(**load(
        "SearchSchema", query="vitamin c", page=3, sort="price_low_to_high", brand="NOW,CGN", category="1855",
        rating="4,5", price_min=5, price_max=12.5, in_stock="true", offer="deal", itested="true",
        only_at_iherb="true", shipping_saver="true", health_topic="105815", attributes="32410,45192",
        weight_range="7", search_within="zinc"))
    assert site.last("fetch_list")[1][1] == [
        ("kw", "vitamin c"), ("sr", "4"), ("bids", "NOW,CGN"), ("cids", "1855"), ("htids", "105815"),
        ("avids", "32410,45192"), ("ratings", "4,5"), ("pmin", "5"), ("pmax", "12.5"), ("soa", "true"),
        ("sit", "true"), ("onlyatiherb", "true"), ("sss", "true"), ("specialtyFilters", "6"),
        ("weightFilters", "7"), ("swkw", "zinc"), ("p", 3)]
    assert out["filters"] == {
        "sort": "price_low_to_high", "brand": ["NOW", "CGN"], "category": 1855, "health_topic": [105815],
        "attributes": [32410, 45192], "rating": [4, 5], "price_min": 5.0, "price_max": 12.5, "in_stock": True,
        "offer": "deal", "itested": True, "only_at_iherb": True, "shipping_saver": True, "weight_range": 7,
        "search_within": "zinc"}


def test_a_value_the_site_would_ignore_is_refused(site):
    with pytest.raises(ValueError, match="attributes: 999999999 is not a value this list offers"):
        api.products_search(**load("SearchSchema", query="vitamin c", attributes="32410,999999999"))
    with pytest.raises(ValueError, match="health_topic: 1 is not"):
        api.products_search(**load("SearchSchema", query="vitamin c", health_topic="1"))
    assert site.count("fetch_list") == 0 and site.count("fetch_search_filters") == 1


def test_a_category_slug_as_a_search_filter_is_looked_up_once(site):
    api.products_search(**load("SearchSchema", query="vitamin c", category="vitamins"))
    assert ("cids", "101072") in site.last("fetch_list")[1][1]
    api.products_search(**load("SearchSchema", query="omega", category="https://www.iherb.com/c/vitamins"))
    assert site.count("fetch_list_filters") == 1
    with pytest.raises(ValueError, match="no category 'no-such-category-zz'"):
        api.products_search(**load("SearchSchema", query="vitamin c", category="no-such-category-zz"))


def test_a_search_for_a_product_code_answers_that_product(site):
    site.list_page = ("product_323.html.gz", "/pr/now-foods-omega-3-fish-oil/323")
    out = api.products_search(**load("SearchSchema", query="NOW-01652"))
    assert out["pagination"]["total_count"] == 1
    row = out["products"][0]
    assert set(row) == {"id", "name", "link", "product_code", "brand", "image", "price", "list_price",
                        "discount_percent", "currency", "price_per_unit", "is_price_shown_in_cart",
                        "cart_discount_message", "rating", "reviews_count", "recent_sales", "flags",
                        "promo_message", "deal_claimed_percent", "is_in_stock", "is_discontinued", "is_trial",
                        "has_more_options", "position"}
    assert (row["id"], row["price"], row["recent_sales"]) == (323, 13.22, "10,000+ sold in 30 days")
    assert site.count("fetch_product_page") == 0        # the page it landed on is the page that was read


def test_a_search_for_a_discontinued_products_code_answers_that_product(site):
    site.list_page = ("product_3154_discontinued.html.gz", "/pr/garden-of-life-cod-liver-oil/3154")
    out = api.products_search(**load("SearchSchema", query="GOL-11136"))
    row = out["products"][0]
    assert (row["id"], row["price"], row["is_discontinued"], row["is_in_stock"]) == (3154, None, True, None)
    assert out["pagination"]["total_count"] == 1


def test_a_brand_slug_of_the_brands_list_is_taken_by_brand_products(site):
    site.list_page = ("search_vitamin_c.html.gz", "/c/café-bustelo")
    out = api.brands_products(**load("BrandProductsSchema", brand="café-bustelo"))
    assert out["brand"]["slug"] == "café-bustelo" and site.last("fetch_list")[1][0] == "/c/café-bustelo"


def test_details_reads_the_data_call_and_the_page_once_each(site):
    out = api.product_details(**load("ProductSchema", product="323"))
    assert out["id"] == 323 and out["upc"] == "733739016522" and out["store"] == STORE
    assert out["website"] == "http://www.nowfoods.com/"
    assert list(out).index("website") < list(out).index("description")
    assert "stock_quantity" not in out["availability"] and "expiry_date" not in out["availability"]
    api.product_details(**load("ProductSchema", product="https://www.iherb.com/pr/x/323"))
    assert site.count("fetch_products") == 1 and site.count("fetch_product_page") == 1


def test_details_by_product_code(site):
    out = api.product_details(**load("ProductSchema", product="now-01652"))
    assert out["id"] == 323
    assert site.calls[0][0] == "fetch_products" and site.calls[0][2]["codes"] == ["NOW01652"]
    assert site.calls[0][2]["query"] == queries.PRODUCT_IDS
    with pytest.raises(NotFound, match="product ZZZ-99999 not found"):
        api.product_details(**load("ProductSchema", product="ZZZ-99999"))


def test_details_of_an_unknown_product_is_not_found(site):
    with pytest.raises(NotFound, match="product 999999999 not found"):
        api.product_details(**load("ProductSchema", product="999999999"))
    assert site.count("fetch_product_page") == 0


def test_the_switches_turn_the_unshown_values_on(site, monkeypatch):
    monkeypatch.setattr(config, "IHERB_RETURN_STOCK_QUANTITY", True)
    monkeypatch.setattr(config, "IHERB_RETURN_EXPIRY_DATE", True)
    monkeypatch.setattr(config, "IHERB_RETURN_IN_CART_PRICE", True)
    out = api.product_details(**load("ProductSchema", product="90771"))
    assert out["availability"]["stock_quantity"] == 3509 and out["availability"]["expiry_date"] == "2026-12-21"
    assert out["price"]["in_cart_amount"] == 7.91 and out["price"]["amount"] == 14.72


def test_bulk_keeps_the_order_and_names_what_it_did_not_find(site):
    out = api.products_bulk(**load("BulkSchema", products="61864,999999999,NOW-01652,ZZZ-99999"))
    assert [p["id"] for p in out["products"]] == [61864, 323] and out["count"] == 2
    assert out["not_found"] == [999999999, "ZZZ-99999"]
    assert out["products"][0]["upc"] is None            # the data call alone
    assert site.count("fetch_products") == 2 and site.count("fetch_product_page") == 0
    same = api.products_bulk(**load("BulkSchema", products="323,NOW-01652,https://www.iherb.com/pr/x/323"))
    assert [p["id"] for p in same["products"]] == [323] and same["not_found"] == []


def test_reviews(site):
    out = api.product_reviews(**load("ReviewsSchema", product="323", sort="newest", rating=5, language="ru",
                                     country="kz", with_images="true"))
    assert out["product_id"] == 323 and out["sort"] == "newest" and len(out["reviews"]) == 20
    assert out["filters"] == {"rating": 5, "language": "ru-RU", "country": "KZ", "with_images": True}
    assert out["reviews_count"] == 78590
    assert out["pagination"] == {"page": 1, "items_per_page": 20, "total_pages": 500, "total_count": 10000}
    assert site.last("fetch_reviews")[2] == {"rating": 5, "language": "ru-RU", "country": "KZ", "translated": False,
                                             "with_images": True, "text": None}


def test_reviews_of_a_product_without_any_and_of_an_unknown_one(site):
    out = api.product_reviews(**load("ReviewsSchema", product="163198"))
    assert out["reviews"] == [] and out["pagination"]["total_count"] == 0
    with pytest.raises(NotFound, match="product 999999999 not found"):
        api.product_reviews(**load("ReviewsSchema", product="999999999"))


def test_review_summary(site):
    out = api.product_review_summary(**load("ReviewSummarySchema", product="323"))
    assert out["product_id"] == 323 and out["ratings_count"] == 86187 and out["summary"]
    bare = api.product_review_summary(**load("ReviewSummarySchema", product="163198"))
    assert bare["summary"] is None and bare["highlights"] == []
    with pytest.raises(NotFound):
        api.product_review_summary(**load("ReviewSummarySchema", product="999999999"))


def test_questions_and_answers(site):
    out = api.product_questions(**load("QuestionsSchema", product="323", limit=10, topic="ingredients"))
    assert len(out["questions"]) == 10 and out["filters"] == {"topic": "ingredients", "language": "en-US"}
    assert out["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 15, "total_count": 145}
    past = api.product_questions(**load("QuestionsSchema", product="323", page=400))
    assert past["questions"] == [] and past["pagination"]["has_next"] is False
    assert api.product_questions(**load("QuestionsSchema", product="163198"))["questions"] == []
    with pytest.raises(NotFound):
        api.product_questions(**load("QuestionsSchema", product="999999999"))
    answers = api.question_answers(**load("AnswersSchema", product="323",
                                          question="5a7737a8-4e1f-4d44-bc48-9c49db8276a4"))
    assert answers["sort"] == "best" and len(answers["answers"]) == 10
    assert answers["pagination"]["total_count"] == 36
    assert api.question_answers(**load("AnswersSchema", product="323", page=9,
                                       question="5a7737a8-4e1f-4d44-bc48-9c49db8276a4"))["answers"] == []
    with pytest.raises(NotFound, match="question 00000000"):
        api.question_answers(**load("AnswersSchema", product="323", question="00000000-0000-0000-0000-000000000000"))


def test_suggestions_and_related(site):
    out = api.products_suggestions(**load("SuggestionsSchema", query="vitam"))
    assert out["query"] == "vitam" and len(out["keywords"]) == 10 and len(out["products"]) == 10
    related = api.products_related(**load("ProductSchema", product="323"))
    assert related["count"] == 15 and related["products"][0]["id"] == 8341
    with pytest.raises(NotFound):
        api.products_related(**load("ProductSchema", product="999999999"))


def test_filters_of_a_search_a_list_and_nothing(site):
    out = api.products_filters(**load("FiltersSchema", query="vitamin c"))
    assert out["query"] == "vitamin c" and out["category"] is None and out["total_count"] == 16524
    assert len(out["filters"]) == 26
    listed = api.products_filters(**load("FiltersSchema", category="vitamins"))
    assert listed["category"] == {"slug": "vitamins", "link": "https://www.iherb.com/c/vitamins", "id": 101072,
                                  "name": "Vitamins"}
    empty = api.products_filters(**load("FiltersSchema", query="qqzzxxkkww"))
    assert empty["filters"] == [] and empty["total_count"] == 0
    with pytest.raises(NotFound):
        api.products_filters(**load("FiltersSchema", category="no-such-category-zz"))


def test_filters_with_a_selection_ask_the_site_for_its_counts(site):
    api.products_filters(**load("FiltersSchema", query="vitamin c", brand="NOW", rating="5", in_stock="true"))
    selection = site.last("fetch_search_filters")[1][1]
    assert selection["brandCodes"] == ["NOW"] and selection["ratings"] == ["5"]
    assert selection["showOnlyAvailable"] is True and selection["categoryIds"] == []


def test_deals_lists(site):
    site.list_page = ("deals.html.gz", "/deals")
    out = api.products_deals(**load("DealsSchema"))
    assert out["type"] == "deals" and out["title"] == "Deals" and len(out["products"]) == 48
    assert all("in_cart_price" not in row for row in out["products"])
    api.products_deals(**load("DealsSchema", type="new", sort="newest", brand="NOW"))
    assert site.last("fetch_list")[1][:2] == ("/new-products", [("sr", "10"), ("bids", "NOW")])
    api.products_deals(**load("DealsSchema", type="trial"))
    assert site.last("fetch_list")[1][0] == "/trial-pricing"


def test_category_products(site):
    site.list_page = ("category_vitamins.html.gz", "/c/vitamins")
    out = api.categories_products(**load("CategoryProductsSchema", category="vitamins", subcategory="1754",
                                         brand="NOW", page=2))
    assert out["category"]["name"] == "Vitamins" and out["category"]["link"] == "https://www.iherb.com/c/vitamins"
    assert [c["name"] for c in out["category"]["breadcrumbs"]] == ["Categories", "Supplements", "Vitamins"]
    assert out["filters"] == {"brand": ["NOW"], "subcategory": [1754]}
    assert site.last("fetch_list")[1][:2] == ("/c/vitamins", [("bids", "NOW"), ("cids", "1754"), ("p", 2)])
    with pytest.raises(NotFound):
        api.categories_products(**load("CategoryProductsSchema", category="no-such-category-zz"))


def test_brand_products_and_the_two_catalog_lists_share_one_page(site):
    site.list_page = ("search_vitamin_c.html.gz", "/c/now-foods")
    out = api.brands_products(**load("BrandProductsSchema", brand="now-foods", category="1855"))
    assert out["brand"]["slug"] == "now-foods" and out["filters"] == {"category": 1855}
    assert site.last("fetch_list")[1][:2] == ("/c/now-foods", [("cids", "1855")])
    brands = api.brands_list(**load("CatalogListSchema"))
    categories = api.categories_list(**load("CatalogListSchema"))
    assert brands["count"] == 1967 and categories["count"] == 8
    assert site.count("fetch_brands_page") == 1


def test_brand_details_by_code_and_by_slug(site):
    out = api.brand_details(**load("BrandSchema", brand="NOW"))
    assert out["code"] == "NOW" and out["website"] == "http://www.nowfoods.com/" and out["store"] == STORE
    assert site.count("fetch_list") == 0
    with pytest.raises(NotFound, match="brand ZZZ not found"):
        api.brand_details(**load("BrandSchema", brand="ZZZ"))
    with pytest.raises(NotFound, match="brand vitamins not found"):     # a page of many brands is not a brand
        api.brand_details(**load("BrandSchema", brand="vitamins"))


def test_a_brand_slug_is_turned_into_its_code_by_its_own_page(site, monkeypatch):
    rows = [{"brand": {"code": "NOW", "name": "NOW Foods"}}] * 3
    monkeypatch.setattr(parsers, "parse_list_page", lambda text, store, *a, **k: {"products": rows})
    out = api.brand_details(**load("BrandSchema", brand="https://www.iherb.com/c/now-foods"))
    assert out["code"] == "NOW" and out["slug"] == "now-foods"
    assert site.last("fetch_list")[1][0] == "/c/now-foods"
    api.brand_details(**load("BrandSchema", brand="now-foods"))
    assert site.count("fetch_list") == 1 and site.count("fetch_brand") == 1


def test_details_of_a_product_whose_page_the_store_does_not_show(site, monkeypatch):
    def gone(product_id, store):
        raise fetch.IherbNotFound("product page not found")
    monkeypatch.setattr(fetch, "fetch_product_page", gone)
    out = api.product_details(**load("ProductSchema", product="323"))
    assert out["id"] == 323 and out["upc"] is None and out["categories"] is None and out["price"]["amount"] == 13.22


def test_a_blocked_product_page_fails_the_call_instead_of_dropping_its_fields(site, monkeypatch):
    def blocked(product_id, store):
        raise fetch.IherbBlocked("challenge page")
    monkeypatch.setattr(fetch, "fetch_product_page", blocked)
    with pytest.raises(Blocked):
        api.product_details(**load("ProductSchema", product="323"))
