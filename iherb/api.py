"""The /iherb/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as on
the answers, so endpoints that read the same thing pay one fetch:

  iherb.product        the data call's record of a product (details, and
                       the one-row answer of a search for a product code)
  iherb.product_page   what only the product page carries (UPC, category
                       paths, first-sold month, shipping weight)
  iherb.product_id     a product code -> its id; "this id exists"
  iherb.brands_page    the Brands A-Z page: brands/list and categories/list
                       are two readings of one fetch
  iherb.list_filters   a list's filters: products/filters, the check of
                       `attributes` / `health_topic` values, and a category
                       slug -> its number

products/details is two upstream calls (the data call, then the product
page for the UPC and the category paths); products/bulk is the data call
alone, so its rows carry null where the page is the only source.

Three values the site's data carries and its pages do not show are returned
only when their config switch is on: the units in stock
(IHERB_RETURN_STOCK_QUANTITY), the best-by date (IHERB_RETURN_EXPIRY_DATE)
and the price behind "See price in cart" (IHERB_RETURN_IN_CART_PRICE).
"""
import config
from cache import cached_call
from iherb import cache_config as ttl
from iherb import fetch, parsers, queries, refs
from iherb.fetch import IherbNotFound, Store
from iherb.parsers import LIST_PAGE_SIZE

_SORT_NAMES = {token: name for name, token in refs.SORTS.items()}
_OFFER_NAMES = {token: name for name, token in refs.OFFERS.items()}
_REVIEW_SORT_NAMES = {token: name for name, token in refs.REVIEW_SORTS.items()}
_QUESTION_SORT_NAMES = {token: name for name, token in refs.QUESTION_SORTS.items()}
_TOPIC_NAMES = {token: name for name, token in refs.QUESTION_TOPICS.items()}
_ANSWER_SORT_NAMES = {token: name for name, token in refs.ANSWER_SORTS.items()}


def _store(data):
    return Store(data["country"], data["currency"], data["language"])


def _store_keys(store):
    return {"country": store.country, "currency": store.currency, "language": store.language}


def _switches():
    return {"stock_quantity": bool(config.IHERB_RETURN_STOCK_QUANTITY),
            "expiry_date": bool(config.IHERB_RETURN_EXPIRY_DATE),
            "in_cart_price": bool(config.IHERB_RETURN_IN_CART_PRICE)}


# ---- products by reference ---------------------------------------------------------------

def _lookup_ids(codes, country, currency, language):
    store = Store(country, currency, language)
    rows = parsers.parse_product_refs(fetch.fetch_products(store, codes=[refs.product_code_plain(c) for c in codes],
                                                           query=queries.PRODUCT_IDS))
    return rows[0] if rows else None


def _product_id(ref, store=None):
    """The id behind a product reference; a product code is looked up
    (cached). Unknown code -> IherbNotFound."""
    kind, value = ref
    if kind == "id":
        return value
    store = store or Store(config.IHERB_DEFAULT_COUNTRY, config.IHERB_DEFAULT_CURRENCY, config.IHERB_DEFAULT_LANGUAGE)
    row = cached_call("iherb.product_id", {"codes": [value], **_store_keys(store)}, _lookup_ids, ttl.PRODUCT_ID_CACHE)
    if not row or not row.get("id"):
        raise IherbNotFound(f"product {value} not found")
    return row["id"]


def _exists(product_id):
    """True when the site knows the product (its review record answers);
    cached, so an empty list is told from an unknown id once."""
    return fetch.fetch_review_summary(product_id, config.IHERB_DEFAULT_LANGUAGE) is not None


def _require_product(product_id):
    if not cached_call("iherb.product_exists", {"product_id": product_id}, _exists, ttl.PRODUCT_ID_CACHE):
        raise IherbNotFound(f"product {product_id} not found")


# ---- list pages --------------------------------------------------------------------------

def _filters_payload(query, slug, country, currency, language):
    store = Store(country, currency, language)
    return fetch.fetch_search_filters(query, None, store) if query else fetch.fetch_list_filters(slug, None, store)


def _list_filters(store, query=None, slug=None):
    """The unfiltered filters of a search or a list page (cached): the
    values a filter may take there, and a list page's own category."""
    return cached_call("iherb.list_filters", {"query": query, "slug": slug, **_store_keys(store)}, _filters_payload,
                       ttl.FILTERS_CACHE)


def _category_id(slug, store):
    """A category slug -> its number (cached): the root of its own filters."""
    def lookup(slug, country, currency, language):
        root = parsers.filter_category(_list_filters(Store(country, currency, language), slug=slug))
        return root["id"] if root else None
    try:
        found = cached_call("iherb.category_id", {"slug": slug, **_store_keys(store)}, lookup, ttl.CATEGORY_ID_CACHE)
    except IherbNotFound:
        found = None
    if not found:
        raise ValueError(f"category: no category '{slug}' on iHerb.")
    return str(found)


def _check_values(data, store, query=None, slug=None):
    """The site ignores an attribute or health topic id it does not know
    and answers the unfiltered list: refuse it instead."""
    asked = {"attributes": data.get("attributes") or [], "health_topic": data.get("health_topic") or []}
    if not any(asked.values()):
        return
    known = {"attributes": set(), "health_topic": set()}
    for entry in parsers.parse_filters(_list_filters(store, query=query, slug=slug))["filters"]:
        if entry["param"] in known:
            known[entry["param"]].update(option["value"] for option in entry["options"])
    for param, values in asked.items():
        unknown = [v for v in values if v not in known[param]]
        if unknown:
            raise ValueError(f"{param}: {', '.join(unknown)} is not a value this list offers; "
                             "products/filters lists the values and their ids.")


def _list_params(data, store, category_key="category"):
    """The query params of a list page for the validated filters, in the page's own names."""
    params = []
    if data.get("sort"):
        params.append(("sr", data["sort"]))
    if data.get("brand_codes"):
        params.append(("bids", ",".join(data["brand_codes"])))
    categories = list(data.get("subcategory") or [])
    if data.get(category_key):
        kind, value = data[category_key]
        categories.append(value if kind == "id" else _category_id(value, store))
    if categories:
        params.append(("cids", ",".join(categories)))
    if data.get("health_topic"):
        params.append(("htids", ",".join(data["health_topic"])))
    if data.get("attributes"):
        params.append(("avids", ",".join(data["attributes"])))
    if data.get("rating"):
        params.append(("ratings", ",".join(data["rating"])))
    if data.get("price_min") is not None:
        params.append(("pmin", _plain_number(data["price_min"])))
    if data.get("price_max") is not None:
        params.append(("pmax", _plain_number(data["price_max"])))
    for key, name in (("in_stock", "soa"), ("itested", "sit"), ("only_at_iherb", "onlyatiherb"),
                      ("shipping_saver", "sss")):
        if data.get(key):
            params.append((name, "true"))
    if data.get("offer"):
        params.append(("specialtyFilters", data["offer"]))
    if data.get("weight_range"):
        params.append(("weightFilters", data["weight_range"]))
    if data.get("search_within"):
        params.append(("swkw", data["search_within"]))
    if data.get("page", 1) > 1:
        params.append(("p", data["page"]))
    return params


def _asked(**filters):
    return {key: value for key, value in filters.items() if value is not None}


def _plain_number(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def _applied(data, brand_key="brand_codes"):
    """The sort and the filters a call asked for, in the request's own
    words (a filter that was not asked for is left out)."""
    category = data.get("category") if isinstance(data.get("category"), tuple) else None
    asked = {
        "sort": _SORT_NAMES.get(data.get("sort")),
        "brand": data.get(brand_key) or None,
        "category": (int(category[1]) if category[0] == "id" else category[1]) if category else None,
        "subcategory": [int(v) for v in data["subcategory"]] if data.get("subcategory") else None,
        "health_topic": [int(v) for v in data["health_topic"]] if data.get("health_topic") else None,
        "attributes": [int(v) for v in data["attributes"]] if data.get("attributes") else None,
        "rating": [int(r) for r in data["rating"]] if data.get("rating") else None,
        "price_min": data.get("price_min"),
        "price_max": data.get("price_max"),
        "in_stock": data.get("in_stock") or None,
        "offer": _OFFER_NAMES.get(data.get("offer")),
        "itested": data.get("itested") or None,
        "only_at_iherb": data.get("only_at_iherb") or None,
        "shipping_saver": data.get("shipping_saver") or None,
        "weight_range": int(data["weight_range"]) if data.get("weight_range") else None,
        "search_within": data.get("search_within"),
    }
    return {key: value for key, value in asked.items() if value is not None}


def _page(path, base_params, data, store, category_key="category"):
    """One list page -> (the parsed page, the path the site answered on)."""
    text, ended = fetch.fetch_list(path, [*base_params, *_list_params(data, store, category_key)], store)
    host = fetch.store_host(store.country)
    return parsers.parse_list_page(text, store, host, config.IHERB_RETURN_IN_CART_PRICE), ended, text


def _listing(page, data):
    rows = page["products"]
    return {
        "filters": _applied(data),
        "products": rows,
        "pagination": parsers.pagination(data["page"], page["total_count"], len(rows), LIST_PAGE_SIZE),
    }


def _with_brand_codes(data, key="brand"):
    """The list filters with the brand codes under their own key (on
    brands/products `brand` is the brand's slug, not a filter)."""
    return {**data, "brand_codes": data.get(key) if isinstance(data.get(key), list) else None}


# ---- products/search ---------------------------------------------------------------------

def _products_search(**data):
    store = _store(data)
    data = _with_brand_codes(data)
    _check_values(data, store, query=data["query"])
    page, ended, text = _page("/search", [("kw", data["query"])], data, store)
    answer = {"query": data["query"], "store": _store_keys(store)}
    if ended.startswith("/pr/"):
        # The site sends a search for a product code straight to that product.
        page_fields = parsers.parse_product_page(text, fetch.store_host(store.country))
        row = (parsers.parse_product(_graph_row(page_fields["id"], store), store, page_fields, **_switches())
               if page_fields.get("id") else None)
        rows = [_as_card(row)] if row else []
        return {**answer, "filters": _applied(data), "products": rows,
                "pagination": parsers.pagination(1, len(rows), len(rows), LIST_PAGE_SIZE)}
    return {**answer, **_listing(page, data)}


def products_search(**data):
    return cached_call("iherb.search", data, _products_search, ttl.LISTING_CACHE)


def _as_card(record):
    """A full product record in the shape of a list row."""
    price = record["price"]
    return {
        "id": record["id"], "name": record["name"], "link": record["link"], "product_code": record["product_code"],
        "brand": {"code": record["brand"]["code"], "name": record["brand"]["name"]},
        "image": record["image"],
        "price": price["amount"],
        "list_price": price["list_amount"] if price["list_amount"] != price["amount"] else None,
        "discount_percent": price["discount_percent"],
        "currency": price["currency"],
        "price_per_unit": price["per_unit"],
        "is_price_shown_in_cart": price["is_shown_in_cart"],
        "cart_discount_message": None,
        "rating": record["rating"], "reviews_count": record["reviews_count"],
        "recent_sales": record["recent_sales"],
        "flags": record["flags"],
        "promo_message": (record["offers"]["promo_code"] or {}).get("message"),
        "deal_claimed_percent": None,
        "is_in_stock": None if record["availability"]["is_discontinued"] else record["availability"]["is_in_stock"],
        "is_discontinued": record["availability"]["is_discontinued"],
        "is_trial": bool(record["offers"]["trial"]),
        "has_more_options": any(len(v["options"]) > 1 for v in record["variants"]),
        "position": 1,
        **({"in_cart_price": price.get("in_cart_amount")} if "in_cart_amount" in price else {}),
    }


# ---- products/details, products/bulk -----------------------------------------------------

def _graph_rows(ids, codes, country, currency, language):
    store = Store(country, currency, language)
    return fetch.fetch_products(store, ids=ids or None, codes=codes or None)


def _graph_row(product_id, store):
    rows = cached_call("iherb.product", {"ids": [product_id], "codes": None, **_store_keys(store)}, _graph_rows,
                       ttl.PRODUCT_CACHE)
    row = rows[0] if rows else None
    if not isinstance(row, dict):
        raise IherbNotFound(f"product {product_id} not found")
    return row


def _page_fields(product_id, country, currency, language):
    store = Store(country, currency, language)
    try:
        text = fetch.fetch_product_page(product_id, store)
    except IherbNotFound:
        return {}       # a product the data call has and the store's site does not show
    return parsers.parse_product_page(text, fetch.store_host(store.country))


def _record(product_id, store):
    """The full record of a product: the data call's row and the product page's own fields."""
    row = _graph_row(product_id, store)
    page = cached_call("iherb.product_page", {"product_id": product_id, **_store_keys(store)}, _page_fields,
                       ttl.PRODUCT_PAGE_CACHE)
    return parsers.parse_product(row, store, page or None, **_switches())


def product_details(**data):
    store = _store(data)
    record = _record(_product_id(data["product"], store), store)
    return {**record, "store": _store_keys(store)}


def _bulk(products, country, currency, language):
    store = Store(country, currency, language)
    ids = [value for kind, value in products if kind == "id"]
    codes = [refs.product_code_plain(value) for kind, value in products if kind == "code"]
    by_id, by_code = {}, {}
    if ids:
        for asked, row in zip(ids, fetch.fetch_products(store, ids=ids)):
            by_id[asked] = row
    if codes:
        for asked, row in zip(codes, fetch.fetch_products(store, codes=codes)):
            by_code[asked] = row
    found, missing, seen = [], [], set()
    for kind, value in products:
        row = by_id.get(value) if kind == "id" else by_code.get(refs.product_code_plain(value))
        if not isinstance(row, dict):
            missing.append(value)
        elif row.get("id") not in seen:     # the same product asked by its id and by its code is one row
            seen.add(row.get("id"))
            found.append(parsers.parse_product(row, store, None, **_switches()))
    return {"store": _store_keys(store), "count": len(found), "products": found, "not_found": missing}


def products_bulk(**data):
    return cached_call("iherb.bulk", {"products": [list(p) for p in data["products"]],
                                      **_store_keys(_store(data)), **_switches()},
                       lambda products, country, currency, language, **_: _bulk([tuple(p) for p in products], country,
                                                                                 currency, language),
                       ttl.PRODUCT_CACHE)


# ---- products/reviews --------------------------------------------------------------------

def _reviews(product_id, page, sort, rating, language, country, translate, with_images, query):
    rows, total = parsers.parse_reviews(fetch.fetch_reviews(
        product_id, page, sort, rating=rating, language=language, country=country, translated=translate,
        with_images=with_images, text=query))
    if not rows and page == 1:
        _require_product(product_id)
    reachable = min(total, fetch.MAX_REVIEW_PAGES * fetch.REVIEWS_PAGE_SIZE)
    return {
        "product_id": product_id,
        "link": refs.product_link(product_id),
        "sort": _REVIEW_SORT_NAMES.get(sort),
        "filters": _asked(rating=rating, language=language, country=country, translate=translate or None,
                          with_images=with_images or None, query=query),
        "reviews_count": total,
        "reviews": rows,
        "pagination": parsers.pagination(page, reachable, len(rows), fetch.REVIEWS_PAGE_SIZE),
    }


def product_reviews(**data):
    data = {"product_id": _product_id(data["product"]), **{k: v for k, v in data.items() if k != "product"}}
    return cached_call("iherb.reviews", data, _reviews, ttl.REVIEWS_CACHE)


def _review_summary(product_id, language):
    summary = fetch.fetch_review_summary(product_id, language)
    if summary is None:
        raise IherbNotFound(f"product {product_id} not found")
    digest = fetch.fetch_review_digest(product_id, language)
    tags = fetch.fetch_review_tags(product_id, language)
    return {"product_id": product_id, "link": refs.product_link(product_id), "language": language,
            **parsers.parse_review_summary(summary, digest, tags)}


def product_review_summary(**data):
    data = {"product_id": _product_id(data["product"]), "language": data["language"]}
    return cached_call("iherb.review_summary", data, _review_summary, ttl.REVIEW_SUMMARY_CACHE)


# ---- products/questions ------------------------------------------------------------------

def _questions(product_id, page, limit, sort, topic, language, query):
    rows, total = parsers.parse_questions(fetch.fetch_questions(product_id, page, limit, sort, topic=topic,
                                                                language=language, text=query))
    if not rows and page == 1:
        _require_product(product_id)
    if not rows and page > 1:
        total = None        # a page past the end answers a total of 0
    return {
        "product_id": product_id,
        "link": refs.product_link(product_id),
        "sort": _QUESTION_SORT_NAMES.get(sort),
        "filters": _asked(topic=_TOPIC_NAMES.get(topic), language=language, query=query),
        "questions": rows,
        "pagination": ({"page": page, "items_per_page": limit, "has_next": False, "total_pages": None,
                        "total_count": None} if total is None
                       else parsers.pagination(page, total, len(rows), limit)),
    }


def product_questions(**data):
    data = {"product_id": _product_id(data["product"]), **{k: v for k, v in data.items() if k != "product"}}
    return cached_call("iherb.questions", data, _questions, ttl.QUESTIONS_CACHE)


def _answers(product_id, question, page, limit, sort):
    rows, total = parsers.parse_answers(fetch.fetch_answers(product_id, question, page, limit, sort))
    if not rows and page == 1:
        _require_product(product_id)
        raise IherbNotFound(f"question {question} not found on product {product_id}")
    return {
        "product_id": product_id,
        "question_id": question,
        "sort": _ANSWER_SORT_NAMES.get(sort),
        "answers": rows,
        "pagination": ({"page": page, "items_per_page": limit, "has_next": False, "total_pages": None,
                        "total_count": None} if not rows
                       else parsers.pagination(page, total, len(rows), limit)),
    }


def question_answers(**data):
    data = {"product_id": _product_id(data["product"]), **{k: v for k, v in data.items() if k != "product"}}
    return cached_call("iherb.answers", data, _answers, ttl.QUESTIONS_CACHE)


# ---- products/suggestions, products/related, products/filters ----------------------------

def _suggestions(query, country, currency, language):
    store = Store(country, currency, language)
    return {"query": query, "store": _store_keys(store),
            **parsers.parse_suggestions(fetch.fetch_suggestions(query, store), store.currency)}


def products_suggestions(**data):
    return cached_call("iherb.suggestions", data, _suggestions, ttl.SUGGESTIONS_CACHE)


def _related(product_id, country, currency, language):
    store = Store(country, currency, language)
    rows = parsers.parse_related(fetch.fetch_related(product_id, store), store.currency)
    if not rows:
        _require_product(product_id)
    return {"product_id": product_id, "link": refs.product_link(product_id), "store": _store_keys(store),
            "count": len(rows), "products": rows}


def products_related(**data):
    store = _store(data)
    return cached_call("iherb.related", {"product_id": _product_id(data["product"], store), **_store_keys(store)},
                       _related, ttl.RELATED_CACHE)


def _selection(data, store):
    """The filters call's body for the filters already chosen (the page builds it from its link)."""
    categories = list(data.get("subcategory") or [])
    if isinstance(data.get("category"), tuple):
        kind, value = data["category"]
        categories.append(value if kind == "id" else _category_id(value, store))
    specials = [data["offer"]] if data.get("offer") else []
    return {
        "categoryIds": categories,
        "healthTopicIds": data.get("health_topic") or [],
        "attributeValueIds": data.get("attributes") or [],
        "brandCodes": data.get("brand") or [],
        "ratings": data.get("rating") or [],
        "weights": [data["weight_range"]] if data.get("weight_range") else [],
        "specials": ",".join(specials),
        "showShippingSaver": bool(data.get("shipping_saver")),
        "showITested": bool(data.get("itested")),
        "searchWithinKeyWord": data.get("search_within") or "",
        "priceMin": data.get("price_min"),
        "priceMax": data.get("price_max"),
        "showOnlyAvailable": bool(data.get("in_stock")),
    }


def _filters(**data):
    store = _store(data)
    query, slug = data.get("query"), data.get("category")
    _check_values(data, store, query=query, slug=slug)
    selection = _selection({**data, "category": None}, store)
    chosen = any(v not in (None, [], "", False) for v in selection.values())
    if not chosen:
        payload = _list_filters(store, query=query, slug=slug)
    elif query:
        payload = fetch.fetch_search_filters(query, selection, store)
    else:
        payload = fetch.fetch_list_filters(slug, selection, store)
    return {
        "query": query,
        "category": ({"slug": slug, "link": refs.list_link(slug, fetch.store_host(store.country)),
                      **(parsers.filter_category(payload) or {"id": None, "name": None})} if slug else None),
        "store": _store_keys(store),
        **parsers.parse_filters(payload),
    }


def _no_filters(answer):
    """A search without a result still lists the sort and three empty filters: return none."""
    return {**answer, "filters": [], "popular_filters": []} if not answer["total_count"] else answer


def products_filters(**data):
    return _no_filters(cached_call("iherb.filters", data, _filters, ttl.FILTERS_CACHE))


# ---- products/deals ----------------------------------------------------------------------

def _products_deals(**data):
    store = _store(data)
    data = _with_brand_codes(data)
    page, _, _ = _page(refs.DEAL_LISTS[data["type"]], [], data, store)
    return {"type": data["type"], "title": page["title"], "store": _store_keys(store), **_listing(page, data)}


def products_deals(**data):
    return cached_call("iherb.deals", data, _products_deals, ttl.LISTING_CACHE)


# ---- categories --------------------------------------------------------------------------

def _brands_page(country, currency, language):
    store = Store(country, currency, language)
    text = fetch.fetch_brands_page(store)
    host = fetch.store_host(store.country)
    return {"brands": parsers.parse_brands(text, host), "departments": parsers.parse_category_menu(text, host)}


def _catalog(store):
    return cached_call("iherb.brands_page", _store_keys(store), _brands_page, ttl.CATALOG_CACHE)


def categories_list(**data):
    store = _store(data)
    departments = _catalog(store)["departments"]
    return {"store": _store_keys(store), "count": len(departments), "departments": departments}


def _categories_products(**data):
    store = _store(data)
    data = _with_brand_codes(data)
    slug = data["category"]
    _check_values(data, store, slug=slug)
    page, _, _ = _page(f"/c/{slug}", [], {**data, "category": None}, store)
    return {
        "category": {"slug": slug, "name": page["title"], "link": refs.list_link(slug, fetch.store_host(store.country)),
                     "description": page["description"], "breadcrumbs": page["breadcrumbs"]},
        "store": _store_keys(store),
        **_listing(page, {**data, "category": None}),
    }


def categories_products(**data):
    return cached_call("iherb.category_products", data, _categories_products, ttl.LISTING_CACHE)


# ---- brands ------------------------------------------------------------------------------

def brands_list(**data):
    store = _store(data)
    brands = _catalog(store)["brands"]
    return {"store": _store_keys(store), "count": len(brands), "brands": brands}


def _brands_products(**data):
    store = _store(data)
    slug = data["brand"]
    data = {**data, "brand_codes": None}
    _check_values(data, store, slug=slug)
    page, _, _ = _page(f"/c/{slug}", [], data, store)
    return {
        "brand": {"slug": slug, "name": page["title"], "link": refs.list_link(slug, fetch.store_host(store.country)),
                  "description": page["description"],
                  "code": next((row["brand"]["code"] for row in page["products"] if row["brand"]["code"]), None)},
        "store": _store_keys(store),
        **_listing(page, data),
    }


def brands_products(**data):
    return cached_call("iherb.brand_products", data, _brands_products, ttl.LISTING_CACHE)


def _brand_code(slug, country, currency, language):
    """A brand slug -> its 3-letter code: the brand code of the products on
    its page. None for a list page that is not one brand's."""
    store = Store(country, currency, language)
    text, _ = fetch.fetch_list(f"/c/{slug}", [], store)
    codes = {row["brand"]["code"] for row in parsers.parse_list_page(text, store)["products"] if row["brand"]["code"]}
    return codes.pop() if len(codes) == 1 else None


def _brand_details(brand, country, currency, language):
    store = Store(country, currency, language)
    kind, value = brand
    if kind == "slug":
        code = cached_call("iherb.brand_code", {"slug": value, **_store_keys(store)}, _brand_code, ttl.CATEGORY_ID_CACHE)
        if not code:
            raise IherbNotFound(f"brand {value} not found")
    else:
        code = value
    return {**parsers.parse_brand(fetch.fetch_brand(code, store)), "store": _store_keys(store)}


def brand_details(**data):
    return cached_call("iherb.brand", {"brand": list(data["brand"]), **_store_keys(_store(data))},
                       lambda brand, country, currency, language: _brand_details(tuple(brand), country, currency,
                                                                                 language),
                       ttl.CATALOG_CACHE)
