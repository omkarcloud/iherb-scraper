"""HTML / JSON -> clean dicts for every /iherb/* endpoint. Pure functions, no I/O.

Fixtures (iherb/fixtures/, captured 2026-12-02 through iherb/fetch.py, the
US store in English unless the name says otherwise):

  list pages      search_vitamin_c, search_no_result, search_past_end,
                  search_cheapest_discontinued (cards without a price),
                  search_japan (the Japanese store, yen),
                  search_germany_euro (decimal commas), deals (prices shown
                  in the cart only), category_vitamins, brand_now_foods
  product pages   product_323, product_3154_discontinued (HTTP 410),
                  product_163198_no_reviews, product_90771_price_in_cart,
                  product_not_found (HTTP 404)
  data call       products_kinds (a normal product, one with variants and a
                  promo code, a new one without reviews, one out of stock,
                  a discontinued one, one not sold in the US, a beauty
                  product on a deal, a price shown in the cart only, an
                  unknown id), products_batch_error, products_by_code,
                  products_japan, brand_NOW, brand_not_found
  catalog calls   filters_search_vitamin_c, filters_search_no_result,
                  filters_category_vitamins, filters_brand_now_foods,
                  suggestions_vitam, suggestions_none, related_323,
                  related_unknown, hosts_JP
  reviews         reviews_323, reviews_323_images_translated, reviews_none,
                  review_summary_323, review_digest_323, review_tags_323,
                  questions_323, questions_323_search_mercury,
                  questions_none, answers_5a7737a8, answers_unknown_question
  the brands page brands_az (every brand, and the category menu)

Three values the site's data carries and its pages do not show are returned
only when the caller of a parser asks for them (the endpoints read the
switches in config): the units in stock, the best-by date, and the price
behind "See price in cart".
"""
import html as html_lib
import math
import re
from urllib.parse import urljoin

import fastjson
from bs4 import BeautifulSoup

from iherb import refs
from scraper_utils.dates import iso_date, iso_datetime
from scraper_utils.text import clean, html_to_text, plain
from scraper_utils.values import amount, as_dict, as_list, bool_or_none, g, number, price_number
from scraper_utils.values import rating as _rating
from scraper_utils.values import to_int

LIST_PAGE_SIZE = 48
DISCONTINUED_STATUS = 1     # status.code of a product the site no longer sells
BRAND_CATEGORY_TYPE = 3     # a brand's own row among its categories (1 = a category it has products in)


# ---- small helpers -------------------------------------------------------------------

def _attr(block, name):
    """The value of an HTML attribute in a block of markup (either quote), unescaped; None when absent or empty."""
    match = re.search(r'\b' + re.escape(name) + r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', block)
    if not match:
        return None
    return clean(match.group(1) if match.group(1) is not None else match.group(2))


def _inner(block, pattern):
    """The plain text inside the first element whose opening tag matches `pattern` (up to its closing tag)."""
    match = re.search(pattern + r"[^>]*>(.*?)</(?:div|span|a|h1|li|bdi|strong)>", block, re.S)
    return plain(match.group(1)) if match else None


def _true(value):
    """'True' / 'true' -> True, 'False' / 'false' -> False, anything else -> None."""
    lowered = str(value).strip().lower() if value is not None else ""
    return True if lowered == "true" else False if lowered == "false" else None


def _digits(value):
    """'391,034' / '391.034' / '391 034' -> 391034 (a count written in the visitor's language)."""
    found = re.sub(r"\D", "", str(value or ""))
    return int(found) if found else None


def _decimals(currency):
    return 3 if currency in refs.THREE_DECIMAL_CURRENCIES else 2


def _money(value, currency):
    """A money amount of the data call in the currency's own precision: cents, or thousandths (BHD, JOD, KWD, OMR)."""
    if _decimals(currency) == 2:
        return amount(value)
    out = number(value)
    return round(out, 3) if isinstance(out, float) else out


def _percent(text):
    match = re.search(r"(\d{1,3})\s*%", text or "")
    return int(match.group(1)) if match else None


def _absolute(link, host):
    link = clean(link)
    return urljoin(host + "/", link) if link else None


def _store(store):
    return {"country": store.country, "currency": store.currency, "language": store.language} if store else None


# ---- list pages (search, category, brand, deals) ---------------------------------------

_CARD_RE = re.compile(r'<div class="product ga-product"(.*?)(?=<div class="product-cell-container|<div class="pagination"|\Z)',
                      re.S)
_RATING_RE = re.compile(r"title='(\d(?:[.,]\d)?)/5 [^']*?([\d.,   ]*\d)[^\d']*'")


def parse_card(block, currency, host=refs.SITE, in_cart_price=False):
    """One product card of a list page. `price` is the price the card
    prints; a card that keeps its price for the cart ("See price in cart")
    prints the list price, and the price behind it is returned as
    `in_cart_price` only when asked."""
    tag = re.search(r'<a href="[^"]*"\s+class="absolute-link product-link"[^>]*>', block)
    if not tag:
        return None
    tag = tag.group(0)
    product_id = to_int(_attr(tag, "data-product-id"))
    if not product_id:
        return None
    shown_in_cart = 'class="see-in-cart"' in block
    cart_discount = _inner(block, r'class="discount-in-cart"')        # "Save 50% in Cart", printed by the card
    discontinued = _true(_attr(tag, "data-ga-is-discontinued"))
    shown = number(_attr(block, 'itemprop="price" content'))
    if shown is None and not discontinued:
        shown = price_number(_inner(block, r'<span class="price\b[^"]*"'), _decimals(currency))
    list_price = price_number(_inner(block, r'<span class="price-olp"'), _decimals(currency))
    rated = _RATING_RE.search(block)
    flags = [plain(f) for f in re.findall(r'<div class="product-flag [^>]*>(.*?)</div>', block, re.S)]
    flags += [plain(f) for f in re.findall(r'<span class="product-cell-label-title">(.*?)</span>', block, re.S)]
    code = _attr(tag, "data-part-number")
    image = re.search(r'<img src="([^"]+)"', block)
    claimed = re.search(r'<div class="super-deals-info">.*?<span class="context-text[^"]*">(.*?)</span>', block, re.S)
    card = {
        "id": product_id,
        "name": _attr(tag, "title"),
        "link": _absolute(_attr(tag, "href"), host),
        "product_code": code,
        "brand": {"code": _attr(tag, "data-ga-brand-id"), "name": _attr(tag, "data-ga-brand-name")},
        "image": refs.image_link(code, to_int(_attr(block, "data-primary-image-index")))
                 or (html_lib.unescape(image.group(1)) if image else None),
        "price": shown,
        "list_price": list_price,
        "discount_percent": _percent(_inner(block, r'<span class="percentage-off"')),
        "currency": currency if shown is not None else None,
        "price_per_unit": (_inner(block, r'<span class="price-perserving"') or "").strip("()") or None,
        "is_price_shown_in_cart": shown_in_cart or bool(cart_discount),
        "cart_discount_message": cart_discount,
        "rating": _rating((rated.group(1) if rated else "").replace(",", ".")),
        "reviews_count": _digits(rated.group(2)) if rated else 0,
        "recent_sales": _inner(block, r'<div class="recent-activity-message-wrapper"'),
        "flags": [f for f in dict.fromkeys(flags) if f],
        "promo_message": _inner(block, r'<div class="public-pcode-message"'),
        "deal_claimed_percent": _percent(plain(claimed.group(1))) if claimed else None,
        "is_in_stock": None if discontinued else not (_true(_attr(tag, "data-ga-is-out-of-stock")) or False),
        "is_discontinued": bool(discontinued),
        "is_trial": _true(_attr(block, "data-istrial")) or False,
        "has_more_options": bool(re.search(r'<div class="more-options">\s*<span', block)),     # sizes, flavors
        "position": to_int(_attr(tag, "data-ga-product-position")),
    }
    if in_cart_price:
        hidden = number(_attr(tag, "data-ga-discount-price")) if card["is_price_shown_in_cart"] else None
        card["in_cart_price"] = hidden if hidden and hidden != shown else None
    return card


def _breadcrumbs(text, host):
    """The trail printed above a page: [[{name, link}, ...], ...], one list per line of the trail."""
    match = re.search(r'<div id="breadCrumbs">(.*?)</div>', text, re.S)
    if not match:
        return []
    trails = []
    for line in re.split(r"<br\s*/?>", match.group(1)):
        trail = [{"name": plain(name), "link": _absolute(link, host)}
                 for link, name in re.findall(r'<a href="([^"]*)"[^>]*>(.*?)</a>', line, re.S)]
        if trail:
            trails.append(trail)
    return trails


def parse_list_page(text, store, host=refs.SITE, in_cart_price=False):
    """A list page -> {title, description, breadcrumbs, total_count, page,
    products}. A page past the end, and a search without a result, have no
    products."""
    products = [card for card in (parse_card(block, store.currency, host, in_cart_price)
                                  for block in _CARD_RE.findall(text)) if card]
    count = re.search(r'id="product-count"[^>]*data-count="(\d+)"', text)
    if not count:       # a page past the end prints only "0 - 16436 of 16436 results"
        count = re.search(r'class="no-results-found-range"[^>]*>\s*0 - (\d+) ', text)
    current = re.search(r'<div class="pagination-selected">\s*<span>(\d+)</span>', text)
    title = re.search(r'<h1 class="sub-header-title"[^>]*>(.*?)</h1>', text, re.S)
    description = re.search(r'<div class="title-description">(.*?)</div>', text, re.S)
    trails = _breadcrumbs(text, host)
    return {
        "title": plain(title.group(1)) if title else None,
        "description": plain(description.group(1)) if description else None,
        "breadcrumbs": trails[0] if trails else [],
        "total_count": int(count.group(1)) if count else (0 if not products else None),
        "page": int(current.group(1)) if current else None,
        "products": products,
    }


def pagination(page, total_count, rows, per_page=LIST_PAGE_SIZE):
    """The pagination block route_glue.paginate reads. The site's two search
    back ends count a few hundred apart, so a page past the last one can
    still be asked for: it is an empty page."""
    return {
        "page": page,
        "items_per_page": per_page,
        "total_pages": math.ceil(total_count / per_page) if total_count is not None else None,
        "total_count": total_count,
        **({} if total_count is not None else {"has_next": rows >= per_page}),
    }


# ---- the product page ------------------------------------------------------------------

_LD_RE = re.compile(r'<script type="application/ld(?:\+|&#x2B;)json">\s*(.*?)\s*</script>', re.S)


def _ld_blocks(text):
    out = []
    for raw in _LD_RE.findall(text):
        try:
            out.append(fastjson.loads(raw))
        except Exception:
            continue
    return [block for block in out if isinstance(block, dict)]


def _spec_items(text):
    """The "Specifications" list of a product page -> {class or label: value text}."""
    match = re.search(r'<ul id="product-specs-list">(.*?)</ul>', text, re.S)
    out = {}
    for item in re.findall(r"<li>(.*?)</li>", match.group(1), re.S) if match else []:
        named = re.search(r'<span class="([a-z-]+)">(.*?)</span>', item, re.S)
        if named:
            out[named.group(1)] = plain(named.group(2))
            continue
        label, _, rest = item.partition(":")
        value = re.search(r"<span>(.*?)</span>", rest, re.S)
        if value and plain(label):
            out[plain(label).lower()] = plain(value.group(1))
    return out


def _month(value):
    """'06/2007' -> '2007-06' (the month a product was first sold)."""
    match = re.match(r"^\s*(\d{1,2})/(\d{4})\s*$", value or "")
    return f"{match.group(2)}-{int(match.group(1)):02d}" if match and 1 <= int(match.group(1)) <= 12 else None


def _measure(value):
    """'0.77 lb' / '0,35 kg' -> {"value": 0.77, "unit": "lb"}."""
    match = re.match(r"^\s*([\d.,]+)\s*([^\d\s].*)$", value or "")
    if not match:
        return None
    return {"value": price_number(match.group(1)), "unit": clean(match.group(2))}


def parse_product_page(text, host=refs.SITE):
    """What only the product page carries: the UPC, the category paths, the
    month the product was first sold, the shipping weight and the "sold in
    30 days" line (plus the page's own copy of the id, the link and the
    product code, to check the two sources against each other)."""
    blocks = _ld_blocks(text)
    product = next((b for b in blocks if b.get("@type") == "Product"), {})
    specs = _spec_items(text)
    canonical = re.search(r'<link rel="canonical" href="([^"]+)"', text)
    upc = clean(product.get("gtin12")) or next((v for k, v in specs.items() if k.startswith("upc")), None)
    trails = _breadcrumbs(text, host)
    # The first line of the trail is the brand ("Brands A-Z > NOW Foods"); the rest are category paths.
    paths = [trail[1:] for trail in trails if len(trail) > 1 and "/catalog/brandsaz" not in (trail[0]["link"] or "")]
    sold = re.search(r'<div class="recent-activity-message">(.*?)</div>', re.sub(r"<svg.*?</svg>", "", text, flags=re.S),
                     re.S)
    return {
        "id": to_int(product.get("productID")),
        "link": html_lib.unescape(canonical.group(1)) if canonical else None,
        "upc": upc if upc and upc.isdigit() else None,
        "product_code": clean(product.get("sku")) or clean(product.get("mpn")),
        "first_available": _month(specs.get("product-sale-date")),
        "shipping_weight": _measure(specs.get("product-shipping-weight-label")),
        "categories": paths,
        "recent_sales": plain(sold.group(1)) if sold else None,
    }


# ---- the data call: a product ----------------------------------------------------------

def _facts_table(markup):
    """The supplement / nutrition facts table -> {serving_size,
    servings_per_container, nutrients: [{name, amount, daily_value}],
    notes}. Rows are read as the label prints them; a heading row inside
    the table ("Omega-3 Fatty Acids:") is a nutrient without an amount."""
    if not markup or "<t" not in markup:
        return None
    soup = BeautifulSoup(markup, "lxml")
    serving_size = per_container = None
    nutrients, notes = [], []
    seen_header = False
    for row in soup.find_all("tr"):
        tds = row.find_all(["td", "th"])
        cells = [clean(cell.get_text(" ", strip=True).replace("\xa0", " ")) for cell in tds]
        filled = [c for c in cells if c]
        if not filled:
            continue
        first = filled[0]
        lowered = first.lower()
        if len(filled) == 1:
            label, _, value = first.partition(":")
            if not seen_header and label.strip().lower() == "serving size" and value.strip():
                serving_size = clean(value)
            elif not seen_header and re.match(r"servings? per", label.strip().lower()) and value.strip():
                per_container = clean(value)
            elif lowered in ("supplement facts", "nutrition facts"):
                continue
            elif seen_header and not re.match(r"^[*†‡§\s]", first) and len(first) < 80 and "daily value" not in lowered:
                nutrients.append({"name": first.rstrip(":"), "amount": None, "daily_value": None})
            else:
                cell = next(td for td in tds if clean(td.get_text(" ", strip=True)))
                notes += [n for n in (clean(line) for line in cell.get_text("\n", strip=True).split("\n")) if n]
            continue
        if "amount per serving" in " ".join(filled).lower() or "daily value" in " ".join(filled).lower():
            seen_header = True
            continue
        seen_header = True
        nutrients.append({"name": cells[0], "amount": cells[1] if len(cells) > 1 else None,
                          "daily_value": cells[2] if len(cells) > 2 else None})
    if not (serving_size or per_container or nutrients):
        return None
    return {"serving_size": serving_size, "servings_per_container": per_container, "nutrients": nutrients,
            "notes": notes}


def _table_text(markup):
    """A facts table as text, one row a line, its cells separated by " | "
    (for a label the structured reading above does not fit)."""
    if not markup:
        return None
    if "<t" not in markup:
        return html_to_text(markup)
    lines = []
    for row in BeautifulSoup(markup, "lxml").find_all("tr"):
        cells = [clean(cell.get_text(" ", strip=True).replace("\xa0", " ")) for cell in row.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines) or None


def _price(node, currency):
    """One price of the data call -> {amount, formatted, per_unit}."""
    node = as_dict(node)
    if node.get("value") is None:
        return None
    return _money(node.get("value"), currency)


def _per_unit(node, metric):
    return clean(g(node, "pricePerUnit", "metric" if metric else "imperial"))


def _category(node):
    node = as_dict(node)
    if not node.get("id") and not node.get("name"):
        return None
    return {"id": to_int(node.get("id")), "name": clean(node.get("name")), "slug": clean(node.get("urlName")),
            "link": clean(node.get("url"))}


def _variants(groupings, currency):
    out = []
    for group in as_list(groupings):
        options = []
        for value in as_list(as_dict(group).get("productGroupingValues")):
            product = as_dict(value.get("product"))
            code = refs.product_code_dashed(product.get("partNumber"))
            hidden = bool(g(product, "price", "isInCartDiscount"))
            price = g(product, "price", "list", "value") if hidden else g(product, "price", "discount", "value")
            options.append({
                "label": clean(g(value, "attributeValue", "label")),
                "product_id": to_int(product.get("id")),
                "product_code": code,
                "name": clean(product.get("label")),
                "link": clean(value.get("productUrl")),
                "image": refs.image_link(code, to_int(g(product, "images", "primary"))),
                "price": _money(price, currency),
                "list_price": _money(g(product, "price", "list", "value"), currency),
                "is_selected": bool(value.get("isSelected")),
                "is_available": bool_or_none(value.get("isAvailable")),
                "is_in_stock": bool_or_none(g(product, "inventory", "hasStock")),
                "is_best_value": bool(value.get("isBestValue")),
            })
        if options:
            out.append({"name": clean(g(group, "attribute", "label")) or clean(g(group, "attribute", "name")),
                        "options": options})
    return out


def _attribute_groups(tags):
    """The "at a glance" attribute groups of a product, each label once:
    [{name, values: [{id, name, link}]}]. A value's id is what the
    `attributes` filter of a list takes."""
    out = {}
    for group in as_list(tags):
        for tag in as_list(as_dict(group).get("tags")):
            label = clean(g(tag, "attribute", "label"))
            if not label:
                continue
            values = out.setdefault(label, {})
            for value in as_list(tag.get("attributeValues")):
                name = clean(as_dict(value).get("label"))
                if name:
                    values.setdefault(name, {"id": to_int(value.get("id")), "name": name,
                                             "link": clean(value.get("url"))})
    return [{"name": label, "values": list(values.values())} for label, values in out.items()]


def _offers(discounts, currency, hide_cart_price):
    """The discounts open on a product, in the data call's own groups."""
    discounts = as_dict(discounts)

    def cut(node, *extra):
        node = as_dict(node)
        if not node:
            return None
        hidden = bool(node.get("isInCartDiscount")) and hide_cart_price
        out = {"discount_percent": None if hidden else number(_round(node.get("discountPercentage"))),
               "price": None if hidden else _money(node.get("discountPrice"), currency)}
        if "isInCartDiscount" in node:
            out["is_shown_in_cart"] = bool(node.get("isInCartDiscount"))
        for key, name in extra:
            out[name] = node.get(key) if not isinstance(node.get(key), str) else clean(node.get(key))
        return out

    promo = as_dict(discounts.get("publicPCode"))
    auto = as_dict(discounts.get("autoApplyPromo"))
    bogo = as_dict(discounts.get("bogo"))
    subscription = as_dict(discounts.get("subscription"))
    manual = as_dict(discounts.get("manualPromo"))
    return {
        "type": clean(discounts.get("type")) if discounts.get("type") != "Unknown" else None,
        "special": cut(discounts.get("special"), ("count", "claimed_count")),
        "trial": cut(discounts.get("trial")),
        "promo_code": {"code": clean(promo.get("promoCode")),
                       "discount_percent": number(_round(promo.get("discountPercentage"))),
                       "message": clean(promo.get("message"))} if promo else None,
        "automatic_promo": {"code": clean(auto.get("promoCode")), "type": clean(auto.get("type")),
                            "discount_percent": number(_round(auto.get("discountPercentage"))),
                            "price": _money(auto.get("discountPrice"), currency),
                            "ends_at": iso_datetime(auto.get("endDate"))} if auto else None,
        "manual_promo": {"discount_percent": number(_round(manual.get("discountPercentage"))),
                         "price": None if manual.get("isMapPrice") and hide_cart_price else _money(manual.get("discountPrice"), currency),
                         "is_minimum_advertised_price": bool_or_none(manual.get("isMapPrice"))} if manual else None,
        "buy_one_get_one": {"id": to_int(bogo.get("id")), "type": clean(bogo.get("type")),
                            "title": clean(bogo.get("title")), "link": clean(bogo.get("url")),
                            "discount_percent": number(_round(bogo.get("discountPercentage")))} if bogo else None,
        "volume": [v for v in (cut(node) for node in as_list(discounts.get("volumes"))) if v],
        "subscription": {"discount_percent": number(_round(subscription.get("discountPercentage"))),
                         "price": _money(subscription.get("discountPrice"), currency),
                         "message": clean(g(subscription, "content", "message"))} if subscription else None,
    }


def _round(value):
    out = number(value)
    return round(out, 2) if out is not None else None


def parse_product(row, store, page=None, stock_quantity=False, expiry_date=False, in_cart_price=False):
    """One product of the data call -> the full record. `page` is the
    parse_product_page() of its page, or None (the bulk endpoint): the
    fields only the page carries are then null."""
    row = as_dict(row)
    page = page or {}
    metric = store.country != refs.DEFAULT_COUNTRY
    code = refs.product_code_dashed(row.get("formattedPartNumber") or row.get("partNumber"))
    brand = as_dict(row.get("brand"))
    brand_name = clean(brand.get("name"))
    name = clean(row.get("name"))
    price = as_dict(row.get("price"))
    inventory = as_dict(row.get("inventory"))
    content = as_dict(row.get("content"))
    spec = as_dict(row.get("specification"))
    reviews = as_dict(g(row, "ugc", "reviews"))
    images = as_dict(row.get("images"))
    discontinued = g(row, "status", "code") == DISCONTINUED_STATUS
    # A price kept for the cart: the page prints the list price and "See price in cart".
    hidden = bool(price.get("isInCartDiscount"))
    selling = price.get("list") if hidden else price.get("discount")
    back = as_dict(inventory.get("backInStockDate"))
    back_date = clean(back.get("raw"))
    website = clean(brand.get("url"))
    brand_link = clean(g(brand, "category", "url"))
    if website and re.match(r"^https?://([a-z]+\.)?iherb\.com(/|$)", website):
        website = None      # iHerb's own brands point at their iHerb page
    pictures = [refs.image_link(code, index) for index in as_list(images.get("list"))]
    record = {
        "id": to_int(row.get("id")),
        "name": f"{brand_name}, {name}" if brand_name and name else name,
        "short_name": clean(row.get("productName")),
        "link": clean(row.get("url")),
        "product_code": code,
        "upc": page.get("upc"),
        "group_id": to_int(row.get("groupId")) or None,
        "brand": {
            "code": clean(brand.get("code")) or clean(row.get("brandCode")),
            "name": brand_name,
            "link": brand_link,
            "logo": clean(brand.get("brandLogoUrl")),
            "is_iherb_brand": bool_or_none(brand.get("isExclusive")),
        },
        "website": website,
        "description": html_to_text(content.get("description")),
        "suggested_use": html_to_text(content.get("suggestedUse")),
        "ingredients": html_to_text(content.get("ingredients")),
        "warnings": html_to_text(content.get("warnings")),
        "supplement_facts": _facts_table(content.get("supplementFacts")),
        "supplement_facts_text": _table_text(content.get("supplementFacts")),
        "package_quantity": clean(row.get("packageQuantity")),
        "size": clean(spec.get("quantity")),
        "potency": clean(spec.get("potency")),
        "weight_lb": number(spec.get("weight")),
        "dimensions_in": {"length": number(spec.get("length")), "width": number(spec.get("width")),
                          "height": number(spec.get("height"))} if spec.get("dimensions") else None,
        "shipping_weight": page.get("shipping_weight"),
        "first_available": page.get("first_available"),
        "image": refs.image_link(code, to_int(images.get("primary"))),
        "images": [p for p in pictures if p],
        "price": {
            "amount": _price(selling, store.currency),
            "list_amount": _price(price.get("list"), store.currency),
            "currency": store.currency if as_dict(price.get("list")).get("value") is not None else None,
            "discount_percent": None if hidden else (number(g(price, "discount", "discountPercentage")) or None),
            "per_unit": _per_unit(selling, metric),
            "subscription_amount": _price(price.get("subscription"), store.currency),
            "subscription_discount_percent": number(g(price, "subscription", "discountPercentage")) or None,
            "is_shown_in_cart": hidden,
            "message": None if hidden and not in_cart_price else clean(price.get("discountMessage")),
            "promo_message": clean(price.get("appliedPromoCodeMessage")),
            "is_hidden": bool(row.get("hidePrice")),
        },
        "offers": _offers(row.get("discounts"), store.currency, not in_cart_price),
        "availability": {
            "is_available": bool_or_none(row.get("isAvailableToPurchase")),
            "is_in_stock": bool_or_none(inventory.get("hasStock")),
            "is_discontinued": discontinued,
            "is_new": bool_or_none(g(row, "status", "isNew")),
            "is_express_delivery": bool_or_none(inventory.get("isExpressDelivery")),
            "back_in_stock_date": (iso_date(f"{back_date[:4]}-{back_date[4:6]}-{back_date[6:8]}")
                                   if back.get("showBackStoreDate") and back_date and len(back_date) == 8 else None),
        },
        "rating": _rating(reviews.get("averageRating")),
        "exact_rating": _rating(reviews.get("averageStar")),
        "reviews_count": to_int(reviews.get("count")) or 0,
        "reviews_link": clean(row.get("reviewUrl")),
        "recent_sales": page.get("recent_sales"),
        "rankings": [{"rank": to_int(r.get("rank")), "category": _category(r.get("category"))}
                     for r in as_list(g(row, "ranking", "byCategory")) if isinstance(r, dict)],
        "categories": page.get("categories") if page else None,
        "health_topics": [{**_category(c), "rank": to_int(c.get("rank"))}
                          for c in as_list(g(row, "tag", "categories")) if isinstance(c, dict) and _category(c)],
        "attributes": _attribute_groups(row.get("attributeTags")),
        "certifications": [{"name": clean(d.get("subtypeName")) or clean(d.get("label")),
                            "label": clean(d.get("label")), "type": clean(d.get("type")),
                            "documents": [clean(u) for u in as_list(d.get("certificateUrls")) if clean(u)],
                            "expires_on": iso_date(d.get("expirationDate"))}
                           for d in as_list(row.get("documents")) if isinstance(d, dict)],
        "flags": [f for f in (clean(as_dict(f).get("displayName")) for f in as_list(row.get("productFlags"))) if f],
        "variants": _variants(row.get("productGroupings"), store.currency),
        "iherb_choice": ({"id": to_int(g(row, "iherbChoice", "id")), "name": clean(g(row, "iherbChoice", "name")),
                          "link": clean(g(row, "iherbChoice", "url"))} if row.get("iherbChoice") else None),
        "restricted_countries": sorted(clean(v.get("countryCode")) for v in as_list(row.get("visibility"))
                                       if isinstance(v, dict) and v.get("visible") is False and v.get("countryCode")),
        "seo": {"title": clean(g(row, "seo", "tag")), "description": clean(g(row, "seo", "metaDescription"))},
    }
    if in_cart_price:
        record["price"]["in_cart_amount"] = _price(price.get("discount"), store.currency) if hidden else None
        record["price"]["in_cart_discount_percent"] = (number(g(price, "discount", "discountPercentage")) or None) if hidden else None
    if stock_quantity:
        record["availability"]["stock_quantity"] = to_int(inventory.get("stock"))
    if expiry_date:
        record["availability"]["expiry_date"] = iso_date(inventory.get("expirationDate"))
    return record


def parse_product_refs(rows):
    """The id lookup's rows -> [{id, product_code, name, link} or None]."""
    return [{"id": to_int(r.get("id")), "product_code": refs.product_code_dashed(r.get("formattedPartNumber")
                                                                                 or r.get("partNumber")),
             "name": clean(r.get("name")), "link": clean(r.get("url"))} if isinstance(r, dict) else None
            for r in as_list(rows)]


# ---- the data call: a brand ------------------------------------------------------------

def parse_brand(brand):
    """A brand of the data call. Its text comes from its own category row
    (type 3) among `categories`; the rest of that list are the categories
    it has products in."""
    brand = as_dict(brand)
    rows = [c for c in as_list(brand.get("categories")) if isinstance(c, dict)]
    own = next((c for c in rows if c.get("type") == BRAND_CATEGORY_TYPE), None)
    category = as_dict(own or brand.get("category"))
    website = clean(brand.get("url"))
    if website and re.match(r"^https?://([a-z]+\.)?iherb\.com(/|$)", website):
        website = None
    sells_in = [c for c in (_category(c) for c in rows if c.get("type") != BRAND_CATEGORY_TYPE) if c]
    return {
        "code": clean(brand.get("code")),
        "name": clean(brand.get("name")),
        "slug": clean(category.get("urlName")) or clean(g(brand, "category", "urlName")),
        "link": clean(category.get("url")) or clean(g(brand, "category", "url")),
        "logo": clean(brand.get("brandLogoUrl")),
        "description": html_to_text(brand.get("description")) or html_to_text(g(category, "content", "description"))
                       or html_to_text(g(brand, "category", "content", "description")),
        "website": website,
        "is_iherb_brand": bool_or_none(brand.get("isExclusive")),
        "is_disabled": bool_or_none(brand.get("isDisabled")),
        "categories_count": len(sells_in),
        "categories": sells_in,
    }


# ---- the catalog's product rows (suggestions, related) ---------------------------------

def parse_catalog_product(row, currency):
    """A product row of the catalog's JSON calls (the search box, the related strip)."""
    row = as_dict(row)
    code = refs.product_code_dashed(row.get("partNumber"))
    hidden = bool(row.get("isInCartDiscount")) or bool(row.get("hidePrice"))
    list_price = _money(row.get("listPriceAmount"), currency)
    price = list_price if hidden else _money(row.get("discountedPriceAmount"), currency)
    flags = [clean(as_dict(row.get(key)).get("displayName")) for key in ("productFlag", "iHerbBrandFlag")]
    return {
        "id": to_int(row.get("id")),
        "name": clean(row.get("name")),
        "link": clean(row.get("url")),
        "product_code": code,
        "brand": {"code": clean(row.get("brandCode")), "name": clean(row.get("brandName"))},
        "image": refs.image_link(code, to_int(row.get("primaryImageIndex"))),
        "price": price,
        "list_price": list_price if list_price != price else None,
        "currency": currency if price is not None else None,
        "is_price_shown_in_cart": bool(row.get("isInCartDiscount")),
        "rating": _rating(row.get("rating")),
        "reviews_count": to_int(row.get("ratingCount")) or 0,
        "flags": [f for f in dict.fromkeys(flags) if f],
        "promo_message": clean(g(row, "publicPCode", "message")),
    }


def parse_suggestions(payload, currency):
    payload = as_dict(payload)
    keywords = []
    for item in as_list(payload.get("suggestions")):
        item = as_dict(item)
        target = as_dict(item.get("category") or item.get("brand") or item.get("healthTopic"))
        text = clean(item.get("text"))
        if text:
            keywords.append({"text": text, "type": (clean(item.get("type")) or "keyword").lower(),
                             "target": {"id": to_int(target.get("id")), "name": clean(target.get("name"))}
                             if target else None,
                             "link": clean(item.get("url"))})
    return {"keywords": keywords,
            "products": [parse_catalog_product(row, currency) for row in as_list(payload.get("products"))]}


def parse_related(payload, currency):
    return [parse_catalog_product(row, currency) for row in as_list(as_dict(payload).get("products"))]


# ---- filters ---------------------------------------------------------------------------

# The site's filter keys -> the request param that takes a value of that filter.
FILTER_PARAMS = {
    "Sort": "sort", "BrandCodes": "brand", "CategoryIds": "category", "HealthTopicIds": "health_topic",
    "AttributeValueIds": "attributes", "Ratings": "rating", "Weights": "weight_range", "Specials": "offer",
    "ShowOnlyiHerb": "only_at_iherb", "ShowOnlyAvailable": "in_stock",
}
_SKIPPED_FILTERS = {"PriceRanges", "Programs", "SpecialsPills", "HideDiscontinued", "HideOutOfStock"}
_SORT_NAMES = {token: name for name, token in refs.SORTS.items()}
_OFFER_NAMES = {token: name for name, token in refs.OFFERS.items()}


def _options(options, key, depth=0):
    out = []
    for option in as_list(options):
        option = as_dict(option)
        value = clean(option.get("value"))
        if value is None:
            continue
        if key == "Sort":
            value = _SORT_NAMES.get(value)
        elif key == "Specials":
            value = _OFFER_NAMES.get(value)
        elif key in ("ShowOnlyiHerb", "ShowOnlyAvailable"):
            value = "true"
        if value is None:
            continue
        row = {"name": plain(option.get("displayName")), "value": value,
               "count": to_int(option.get("count")) if key != "Sort" else None}
        children = _options(option.get("options"), key, depth + 1) if depth < 6 else []
        if children:
            row["children"] = children
        out.append(row)
    return out


def parse_filters(payload):
    """The filters call -> {total_count, filters: [{name, param, options}],
    popular_filters}. `param` is the request param a value of that filter
    goes into; price is left to price_min / price_max."""
    payload = as_dict(payload)
    filters = []
    for entry in as_list(payload.get("filters")):
        entry = as_dict(entry)
        key = entry.get("key")
        if key in _SKIPPED_FILTERS or key not in FILTER_PARAMS:
            continue
        options = _options(entry.get("options"), key)
        if not options:
            continue
        filters.append({"name": plain(entry.get("displayName")) or plain(entry.get("filterName")),
                        "param": FILTER_PARAMS[key], "options": options})
    return {"total_count": to_int(payload.get("totalProductCount")) or 0, "filters": filters,
            "popular_filters": _popular(payload.get("popularFilters"))}


def _popular(entries):
    """The shortcuts the site prints above a list ("4-star & up"): [{name, param, values}]."""
    out = []
    for entry in as_list(entries):
        selection = next(iter(as_list(as_dict(entry).get("selections"))), None)
        if not isinstance(selection, dict):
            continue
        key = selection.get("filterKey")
        values = [clean(v) for v in as_list(selection.get("values")) if clean(v)]
        if key == "Programs":           # the site's "programs" link param is ignored; these three have params of their own
            param, values = ("itested", ["true"]) if values == ["10"] else ("offer", ["iherb_brands"]) \
                if values == ["7"] else ("offer", ["subscribe_and_save"]) if values == ["13"] else (None, values)
        else:
            param = FILTER_PARAMS.get(key)
        if param and values:
            out.append({"name": plain(entry.get("displayName")), "param": param, "values": values})
    return out


def filter_category(payload):
    """The category a list page's filters are rooted at: {id, name}, or None
    (a search, a brand: their root is "All Categories")."""
    for entry in as_list(as_dict(payload).get("filters")):
        if as_dict(entry).get("key") == "CategoryIds":
            root = next(iter(as_list(entry.get("options"))), None)
            if isinstance(root, dict) and clean(root.get("value")):
                return {"id": to_int(root.get("value")), "name": plain(root.get("displayName"))}
    return None


# ---- reviews ---------------------------------------------------------------------------

def _profile(row, reviewer=False):
    """The writer of a review, a question or an answer. A review also
    carries the writer's country, badge and activity counts; the question
    and answer calls send the name, the profile and the picture only."""
    info = as_dict(row.get("profileInfo"))
    username = clean(info.get("username")) or clean(row.get("customerProfileLink"))
    thumbs = [clean(as_dict(t).get("fullPath")) for t in as_list(g(info, "image", "thumbnails"))]
    profile = {
        "name": clean(info.get("displayname")) or clean(row.get("customerNickname")),
        "username": username,
        "link": f"{refs.SITE}/me/{username}" if username else None,
        "image": next((t for t in reversed(thumbs) if t), None),
    }
    if reviewer:
        summary = as_dict(info.get("ugcSummary"))
        badge = as_dict(info.get("badge"))
        profile.update({
            "country": clean(info.get("country")),
            "badge": clean(badge.get("title")) or clean(badge.get("name")),
            "reviews_count": to_int(summary.get("reviewCount")),
            "answers_count": to_int(summary.get("answerCount")),
            "images_count": to_int(summary.get("imageCount")),
            "helpful_votes": to_int(summary.get("helpfulCount")),
        })
    return profile


def parse_review(row):
    row = as_dict(row)
    stars = number(row.get("ratingValue"))
    pictures = [clean(g(image, "paths", "l")) or clean(g(image, "paths", "m")) or clean(g(image, "paths", "s"))
                for image in as_list(row.get("images"))]
    return {
        "id": clean(row.get("id")),
        "title": clean(row.get("reviewTitle")),
        "text": clean_text(row.get("reviewText")),
        "rating": number(stars / 10) if stars is not None else None,
        "posted_at": iso_datetime(row.get("postedDate")),
        "language": clean(row.get("languageCode")),
        "translated_to": clean(row.get("translatedTo")),
        "country": clean(row.get("countryCode")),
        "is_verified_purchase": bool_or_none(row.get("verifiedPurchase")),
        "is_rewarded": bool_or_none(row.get("hasRewarded")),
        "helpful_votes": to_int(row.get("helpfulYes")) or 0,
        "unhelpful_votes": to_int(row.get("helpfulNo")) or 0,
        "images": [p for p in pictures if p],
        "reviewer": _profile(row, reviewer=True),
    }


def clean_text(value):
    """A review or answer body: its lines kept, marks the site's text search adds removed."""
    if not isinstance(value, str):
        return None
    text = html_lib.unescape(re.sub(r"</?mark>", "", value))
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.replace("\r", "\n").split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return out or None


def parse_reviews(payload):
    """One page of reviews -> (rows, total)."""
    payload = as_dict(payload)
    return [parse_review(row) for row in as_list(payload.get("items"))], to_int(payload.get("totalCount")) or 0


_STARS = (("five", 5, "fiveStar"), ("four", 4, "fourStar"), ("three", 3, "threeStar"), ("two", 2, "twoStar"),
          ("one", 1, "oneStar"))


def parse_review_summary(summary, digest, tags):
    """The review summary of a product: the star histogram, the count per
    language, the site's written summary and its highlight tags."""
    summary, digest, tags = as_dict(summary), as_dict(digest), as_dict(tags)
    rating = as_dict(summary.get("rating"))
    # The site picks a most helpful positive and critical review for the language asked.
    picked = next((l for l in as_list(summary.get("languages"))
                   if isinstance(l, dict) and (l.get("topPositiveReview") or l.get("topCriticalReview"))), {})
    return {
        "rating": _rating(rating.get("averageRating")),
        "exact_rating": _rating(rating.get("calculatedRating")),
        "ratings_count": to_int(rating.get("count")) or 0,
        "stars": [{"stars": stars, "count": to_int(g(rating, key, "count")) or 0,
                   "percent": to_int(g(rating, key, "percentage")) or 0} for _, stars, key in _STARS],
        "languages": [{"code": clean(l.get("languageCode")), "name": clean(l.get("languageName")),
                       "count": to_int(l.get("count")) or 0}
                      for l in as_list(summary.get("languages"))
                      if isinstance(l, dict) and l.get("languageCode") != "all" and to_int(l.get("count"))],
        "summary": clean(digest.get("content")),
        "highlights": [{"text": clean(t.get("name")), "is_positive": t.get("classification") == 0}
                       for t in as_list(tags.get("tags")) if isinstance(t, dict) and clean(t.get("name"))],
        "top_positive_review": parse_review(picked["topPositiveReview"]) if picked.get("topPositiveReview") else None,
        "top_critical_review": parse_review(picked["topCriticalReview"]) if picked.get("topCriticalReview") else None,
    }


# ---- questions and answers -------------------------------------------------------------

def parse_answer(row):
    row = as_dict(row)
    return {
        "id": clean(row.get("id")),
        "text": clean_text(row.get("content")),
        "posted_at": iso_datetime(row.get("postedDate")),
        "is_best": bool(row.get("isBest")),
        "is_verified_purchase": bool_or_none(row.get("verifiedPurchase")),
        "is_rewarded": bool_or_none(row.get("hasRewarded")),
        "author_type": clean(row.get("userType")),
        "helpful_votes": to_int(row.get("helpfulYes")) or 0,
        "unhelpful_votes": to_int(row.get("helpfulNo")) or 0,
        "author": _profile(row),
    }


def parse_question(row):
    row = as_dict(row)
    answers = [parse_answer(answer) for answer in as_list(row.get("answers"))]
    return {
        "id": clean(row.get("id")),
        "text": clean_text(row.get("content")),
        "posted_at": iso_datetime(row.get("postedDate")),
        "answers_count": to_int(row.get("answerCount")) or 0,
        "top_answer": answers[0] if answers else None,
        "author": _profile(row),
    }


def parse_questions(payload):
    payload = as_dict(payload)
    return [parse_question(row) for row in as_list(payload.get("items"))], to_int(payload.get("totalCount")) or 0


def parse_answers(payload):
    payload = as_dict(payload)
    return [parse_answer(row) for row in as_list(payload.get("items"))], to_int(payload.get("totalCount")) or 0


# ---- the brands page: every brand, and the category menu -------------------------------

def parse_brands(text, host=refs.SITE):
    """The Brands A-Z list -> [{name, slug, link}] in the page's own
    (alphabetical) order, each brand once."""
    start = text.find('id="brands-az"')
    if start == -1:
        start = text.find('class="brands-list"')
    section = text[start:] if start != -1 else text
    out = {}
    for link, label, name in re.findall(
            r'<a href="([^"]+/c/[^"]+)"\s+data-ga-event-action="Click Trending Brands"\s+'
            r'data-ga-event-label="([^"]*)">(.*?)</a>', section, re.S):
        link = _absolute(link, host)
        slug = link.rstrip("/").rsplit("/", 1)[-1]
        if slug and slug not in out:
            out[slug] = {"name": plain(name) or clean(label), "slug": slug, "link": link}
    return list(out.values())


def parse_category_menu(text, host=refs.SITE):
    """The category menu every page carries -> the departments, each with
    its groups of categories: [{id, name, groups: [{name, slug, link,
    categories: [{name, slug, link}]}]}]."""
    departments = []
    panels = list(re.finditer(r'<div[^>]*class="[^"]*mega-menu-[A-Za-z-]+"[^>]*data-category-name="([^"]*)"[^>]*'
                              r'data-brands-category-id="(\d+)"[^>]*>', text))
    for index, panel in enumerate(panels):
        category_id = int(panel.group(2))
        if not category_id:
            continue    # Brands A-Z, Deals, New: not a department
        end = panels[index + 1].start() if index + 1 < len(panels) else panel.end() + 200000
        body = text[panel.end():end]
        groups = []
        for column in re.split(r'<div class="type-heading\s*">', body)[1:]:
            links = re.findall(r'<a class="menu-link[^"]*"\s+href="([^"]+)"[^>]*>(.*?)</a>', column, re.S)
            rows = [{"name": plain(name), "slug": _slug(link), "link": _absolute(link, host)}
                    for link, name in links if "/c/" in link and plain(name)]
            if rows:
                groups.append({**rows[0], "categories": rows[1:]})
        if groups:
            departments.append({"id": category_id, "name": clean(panel.group(1)), "groups": groups})
    return departments


def _slug(link):
    return html_lib.unescape(link).split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
