"""Offline tests for the iHerb parsers and reference resolvers.

    python -m pytest iherb/test_parsers.py -q

Fixtures are real answers of iherb.com captured 2026-12-02 through
iherb/fetch.py (iherb/fixtures/; the list in parsers.py's docstring). No
network.
"""
import copy
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iherb import parsers as P, refs  # noqa: E402
from iherb.fetch import Store  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
US = Store("US", "USD", "en-US")
DE = Store("DE", "EUR", "de-DE")
ROW_KEYS = {"id", "name", "link", "product_code", "brand", "image", "price", "list_price", "discount_percent",
            "currency", "price_per_unit", "is_price_shown_in_cart", "cart_discount_message", "rating",
            "reviews_count", "recent_sales", "flags", "promo_message", "deal_claimed_percent", "is_in_stock",
            "is_discontinued", "is_trial", "has_more_options", "position"}


def fixture(name):
    path = os.path.join(FX, name)
    if name.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return f.read()
    with open(path, encoding="utf-8") as f:
        return json.load(f) if name.endswith(".json") else f.read()


@pytest.fixture(scope="module")
def kinds():
    return fixture("products_kinds.json")["data"]["products"]


@pytest.fixture(scope="module")
def search():
    return P.parse_list_page(fixture("search_vitamin_c.html.gz"), US)


@pytest.fixture(scope="module")
def deals():
    return P.parse_list_page(fixture("deals.html.gz"), US)


# ---- refs --------------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("323", ("id", 323)),
    ("NOW-01652", ("code", "NOW-01652")),
    ("now01652", ("code", "NOW-01652")),
    ("https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323", ("id", 323)),
    ("https://jp.iherb.com/pr/x/61864?rcode=abc", ("id", 61864)),
    ("https://www.iherb.com/r/now-foods-omega-3/323", ("id", 323)),
    ("iherb.com/pr/323", ("id", 323)),
    ("/pr/some-slug/5", ("id", 5)),
])
def test_resolve_product(value, expected):
    assert refs.resolve_product(value) == expected


@pytest.mark.parametrize("value", ["", "0", "vitamin c", "NOW-1652", "https://www.amazon.com/dp/B000",
                                   "https://www.iherb.com/c/vitamins", "https://www.iherb.com/"])
def test_resolve_product_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_product(value)


def test_resolve_products_keeps_the_order_and_drops_repeats():
    assert refs.resolve_products("323, NOW-01652,323 ,https://www.iherb.com/pr/x/61864") == \
        [("id", 323), ("code", "NOW-01652"), ("id", 61864)]
    with pytest.raises(ValueError, match="At most 50"):
        refs.resolve_products(",".join(str(n) for n in range(1, 52)))
    with pytest.raises(ValueError):
        refs.resolve_products(" , ")


def test_list_and_brand_resolvers():
    assert refs.resolve_category("Omega-3-Fish-Oil") == "omega-3-fish-oil"
    assert refs.resolve_category("https://www.iherb.com/c/vitamins?sr=2") == "vitamins"
    assert refs.resolve_brand("https://kr.iherb.com/c/now-foods") == "now-foods"
    assert refs.resolve_brand("Café-Bustelo") == "café-bustelo"         # the slug the Brands A-Z page links
    assert refs.resolve_brand("https://www.iherb.com/c/caf%C3%A9-bustelo") == "café-bustelo"
    assert refs.resolve_category_filter("1855") == ("id", "1855")
    assert refs.resolve_category_filter("supplements") == ("slug", "supplements")
    assert refs.resolve_brand_or_code("NOW") == ("code", "NOW")
    assert refs.resolve_brand_or_code("kal") == ("slug", "kal")
    assert refs.resolve_question("5A7737A8-4e1f-4d44-bc48-9c49db8276a4") == "5a7737a8-4e1f-4d44-bc48-9c49db8276a4"
    for bad in ("Not A Slug!", "https://www.iherb.com/pr/x/323", "https://example.com/c/vitamins"):
        with pytest.raises(ValueError):
            refs.resolve_category(bad)
    with pytest.raises(ValueError):
        refs.resolve_question("123")


def test_product_codes_and_image_links():
    assert refs.product_code_plain("now-01652") == "NOW01652"
    assert refs.product_code_dashed("NOW01652") == "NOW-01652"
    assert refs.product_code_dashed("323") is None
    assert refs.image_link("NOW-01652", 88) == \
        "https://cloudinary.images-iherb.com/image/upload/f_auto,q_auto:eco/images/now/now01652/y/88.jpg"
    assert refs.image_link(None, 88) is None and refs.image_link("NOW-01652", None) is None


def test_the_store_tables_are_the_sites_lists():
    assert {"US", "JP", "DE", "KR", "SA"} <= refs.COUNTRIES and "KP" not in refs.COUNTRIES
    assert {"USD", "EUR", "JPY", "KWD"} <= refs.CURRENCIES
    assert {"en-US", "ja-JP", "zh-HK"} <= refs.LANGUAGES and len(refs.LANGUAGES) == 46


# ---- list pages --------------------------------------------------------------------------

def test_search_page(search):
    assert search["total_count"] == 16436 and search["page"] == 1
    rows = search["products"]
    assert len(rows) == 48 and [r["position"] for r in rows] == list(range(1, 49))
    assert all(set(r) == ROW_KEYS for r in rows)
    first = rows[0]
    assert first["id"] == 61864
    assert first["name"] == "California Gold Nutrition, Gold C®, USP Grade Vitamin C, 1,000 mg, 60 Veggie Capsules"
    assert first["link"] == ("https://www.iherb.com/pr/california-gold-nutrition-gold-c-usp-grade-vitamin-c-"
                             "1-000-mg-60-veggie-capsules/61864")
    assert first["product_code"] == "CGN-00931"
    assert first["brand"] == {"code": "CGN", "name": "California Gold Nutrition"}
    assert first["image"].endswith("/images/cgn/cgn00931/y/383.jpg")
    assert (first["price"], first["currency"], first["price_per_unit"]) == (6.42, "USD", "$0.11/serving")
    assert (first["rating"], first["reviews_count"]) == (4.8, 391039)
    assert first["recent_sales"] == "30K+ sold in 30 days"
    assert first["flags"] == ["Quality Pick"]
    assert first["promo_message"] == "30% off code: BFCMSALE30"
    assert first["is_in_stock"] is True and first["is_discontinued"] is False
    assert all(r["price"] is not None and r["currency"] == "USD" for r in rows)
    assert len({r["id"] for r in rows}) == 47        # the site lists one product twice on this page


def test_a_search_without_a_result_and_a_page_past_the_end():
    empty = P.parse_list_page(fixture("search_no_result.html.gz"), US)
    assert empty["products"] == [] and empty["total_count"] == 0
    past = P.parse_list_page(fixture("search_past_end.html.gz"), US)
    assert past["products"] == [] and past["total_count"] == 16436


def test_discontinued_cards_have_no_price():
    rows = P.parse_list_page(fixture("search_cheapest_discontinued.html.gz"), US)["products"]
    gone = [r for r in rows if r["is_discontinued"]]
    assert [r["id"] for r in gone][:1] == [3154] and len(gone) == 4
    for row in gone:
        assert row["price"] is None and row["currency"] is None and row["is_in_stock"] is None
        assert row["rating"] and row["name"]
    assert len([r for r in rows if r["price"] is not None]) == 44
    # The cheapest first (an out-of-stock card prints its list price and is sorted by its discounted one).
    priced = [r["price"] for r in rows if r["price"] is not None and r["is_in_stock"]]
    assert priced == sorted(priced)
    discounted = next(r for r in rows if r["list_price"])
    assert discounted["list_price"] > discounted["price"] and discounted["discount_percent"]


def test_a_store_in_another_language_and_currency():
    page = P.parse_list_page(fixture("search_germany_euro.html.gz"), DE, "https://de.iherb.com")
    first = page["products"][0]
    assert first["link"].startswith("https://de.iherb.com/pr/")
    assert (first["price"], first["list_price"], first["discount_percent"], first["currency"]) == (27.77, 66.09, 58, "EUR")
    assert first["price_per_unit"] == "9,26 €/Stück"
    assert (first["rating"], first["reviews_count"]) == (4.7, 67)
    assert first["flags"] == ["Ausprobieren!"] and first["is_trial"] is True
    assert first["recent_sales"] == "750+ Verkäufe in 30 Tagen"
    assert page["total_count"] == 12464


def test_deals_page_and_the_price_kept_for_the_cart(deals):
    assert deals["title"] == "Deals" and deals["total_count"] == 393
    rows = deals["products"]
    hidden = [r for r in rows if r["is_price_shown_in_cart"]]
    assert len(hidden) == 7
    first = rows[0]
    # "See price in cart": the card prints the list price, and no discount.
    assert (first["id"], first["price"], first["list_price"], first["discount_percent"]) == (90771, 14.72, None, None)
    assert "in_cart_price" not in first
    printed = next(r for r in rows if r["cart_discount_message"])
    assert printed["cart_discount_message"] == "Save 50% in Cart" and printed["price"] == 22
    deal = next(r for r in rows if r["id"] == 68171)
    assert (deal["price"], deal["list_price"], deal["discount_percent"]) == (5.37, 17.33, 69)
    assert "Deal" in deal["flags"]
    assert sorted({r["deal_claimed_percent"] for r in rows if r["deal_claimed_percent"]})[:2] == [10, 13]
    assert any("FSA/HSA eligible" in r["flags"] for r in rows)
    assert sum(r["has_more_options"] for r in rows) == 17 and rows[0]["has_more_options"] is True


def test_the_in_cart_price_is_returned_only_when_asked(deals):
    asked = P.parse_list_page(fixture("deals.html.gz"), US, in_cart_price=True)["products"]
    assert asked[0]["in_cart_price"] == 7.91 and asked[0]["price"] == 14.72
    shown = next(r for r in asked if not r["is_price_shown_in_cart"])
    assert shown["in_cart_price"] is None
    assert all("in_cart_price" not in r for r in deals["products"])


def test_category_page_header():
    page = P.parse_list_page(fixture("category_vitamins.html.gz"), US)
    assert page["title"] == "Vitamins" and page["description"].startswith("Discover multivitamins")
    assert [c["name"] for c in page["breadcrumbs"]] == ["Categories", "Supplements", "Vitamins"]
    assert page["breadcrumbs"][-1]["link"] == "https://www.iherb.com/c/vitamins"
    assert page["total_count"] == 4454 and len(page["products"]) == 48


def test_pagination_block():
    assert P.pagination(2, 16436, 48) == {"page": 2, "items_per_page": 48, "total_pages": 343, "total_count": 16436}
    assert P.pagination(1, 0, 0) == {"page": 1, "items_per_page": 48, "total_pages": 0, "total_count": 0}
    assert P.pagination(3, None, 48)["has_next"] is True and P.pagination(3, None, 5)["has_next"] is False


# ---- the product page --------------------------------------------------------------------

def test_product_page():
    page = P.parse_product_page(fixture("product_323.html.gz"))
    assert page == {
        "id": 323,
        "link": "https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323",
        "upc": "733739016522",
        "product_code": "NOW-01652",
        "first_available": "2007-06",
        "shipping_weight": {"value": 0.77, "unit": "lb"},
        "categories": [[
            {"name": "Supplements", "link": "https://www.iherb.com/c/supplements"},
            {"name": "Omegas & Fish Oils (EPA DHA)", "link": "https://www.iherb.com/c/omegas-fish-oils-epa-dha"},
            {"name": "Omega-3 Fish Oil", "link": "https://www.iherb.com/c/omega-3-fish-oil"}]],
        "recent_sales": "10,000+ sold in 30 days",
    }


def test_product_pages_of_other_kinds():
    gone = P.parse_product_page(fixture("product_3154_discontinued.html.gz"))
    assert (gone["id"], gone["upc"], gone["first_available"], gone["recent_sales"]) == (3154, "658010111362", "2007-05", None)
    new = P.parse_product_page(fixture("product_163198_no_reviews.html.gz"))
    assert new["first_available"] == "2026-11" and len(new["categories"]) == 2
    assert [c["name"] for c in new["categories"][1]] == ["Supplements", "Vitamins", "Vitamin C"]
    kids = P.parse_product_page(fixture("product_90771_price_in_cart.html.gz"))
    assert kids["upc"] == "047469075309" and kids["categories"][0][0]["name"] == "Baby & Kids"


def test_a_page_that_is_not_a_product_page_parses_to_nulls():
    page = P.parse_product_page(fixture("product_not_found.html"))
    assert page["id"] is None and page["upc"] is None and page["categories"] == []


# ---- the data call -----------------------------------------------------------------------

def test_product_record(kinds):
    page = P.parse_product_page(fixture("product_323.html.gz"))
    product = P.parse_product(kinds[0], US, page)
    assert product["id"] == 323
    assert product["name"] == "NOW Foods, Omega-3 Fish Oil, Molecularly Distilled, 1,000 mg, 200 Softgels"
    assert product["short_name"] == "Omega-3 Fish Oil, Molecularly Distilled"
    assert product["link"].endswith("/323") and product["product_code"] == "NOW-01652"
    assert product["upc"] == "733739016522"
    assert product["brand"] == {"code": "NOW", "name": "NOW Foods", "link": "https://www.iherb.com/c/now-foods",
                                "logo": "https://s3.images-iherb.com/brand/logo/NOW/1734379942.png",
                                "is_iherb_brand": False}
    assert product["website"] == "http://www.nowfoods.com/"
    assert product["description"].startswith("- Cardiovascular Support") and "<" not in product["description"]
    assert product["suggested_use"] == "Take 2 softgels twice daily with food."
    assert product["ingredients"].startswith("Softgel capsule [bovine gelatin")
    assert (product["package_quantity"], product["size"], product["potency"]) == ("200 count", "200 Softgels", "1,000 mg")
    assert product["weight_lb"] == 0.765
    assert product["dimensions_in"] == {"length": 5.4, "width": 3.05, "height": 3.05}
    assert product["shipping_weight"] == {"value": 0.77, "unit": "lb"} and product["first_available"] == "2007-06"
    assert len(product["images"]) == 6 and product["image"] == product["images"][0]
    assert product["image"] in fixture("product_323.html.gz").replace("/v/88.jpg", "/y/88.jpg")
    assert product["price"] == {
        "amount": 13.22, "list_amount": 13.22, "currency": "USD", "discount_percent": None,
        "per_unit": "$0.13/serving", "subscription_amount": 12.56, "subscription_discount_percent": 5,
        "is_shown_in_cart": False, "message": None, "promo_message": None, "is_hidden": False}
    assert product["availability"] == {"is_available": True, "is_in_stock": True, "is_discontinued": False,
                                       "is_new": False, "is_express_delivery": False, "back_in_stock_date": None}
    assert (product["rating"], product["exact_rating"], product["reviews_count"]) == (4.8, 4.75, 86187)
    assert product["rankings"][0] == {"rank": 7, "category": {
        "id": 1542, "name": "Omegas & Fish Oils (EPA DHA)", "slug": "omegas-fish-oils-epa-dha",
        "link": "https://www.iherb.com/c/omegas-fish-oils-epa-dha"}}
    assert product["categories"][0][-1]["name"] == "Omega-3 Fish Oil"
    assert {"name": "Serving size", "values": [{"id": 49764, "name": "2 softgels", "link": None}]} in product["attributes"]
    assert product["certifications"][0]["name"] == "GMP certified"
    assert [v["name"] for v in product["variants"]] == ["Potency", "Package quantity"]
    selected = [o for o in product["variants"][1]["options"] if o["is_selected"]]
    assert selected[0]["product_id"] == 323 and selected[0]["label"] == "200 count" and selected[0]["price"] == 13.22
    assert product["restricted_countries"] == ["BA"]
    assert product["seo"]["title"].endswith("| iHerb")


def test_supplement_facts(kinds):
    facts = P.parse_product(kinds[0], US)["supplement_facts"]
    assert (facts["serving_size"], facts["servings_per_container"]) == ("2 Softgels", "100")
    assert facts["nutrients"][1] == {"name": "Total Fat", "amount": "2 g", "daily_value": "3%**"}
    assert {"name": "Omega-3 Fatty Acids", "amount": None, "daily_value": None} in facts["nutrients"]
    assert facts["notes"] == ["**Percent Daily Values are based on a 2,000 calorie diet.",
                              "†Daily Value not established."]
    text = P.parse_product(kinds[1], US)["supplement_facts_text"]
    assert "Vitamin C (as Ascorbic Acid) | 1,000 mg | 1,111%" in text.split("\n")
    assert P.parse_product(kinds[7], US)["supplement_facts"]["servings_per_container"] == "90"
    assert P.parse_product(kinds[5], US)["supplement_facts"] is None           # the site sends none
    assert P.parse_product(kinds[6], US)["supplement_facts"] is None           # a beauty product: ""


def test_the_rows_without_a_page_carry_null_where_the_page_is_the_source(kinds):
    product = P.parse_product(kinds[0], US)
    assert product["upc"] is None and product["categories"] is None and product["first_available"] is None
    assert product["shipping_weight"] is None and product["recent_sales"] is None


def test_product_with_variants_flags_and_a_promo_code(kinds):
    product = P.parse_product(kinds[1], US)
    assert product["flags"] == ["Quality Pick", "iHerb Brands", "iTested"]
    assert product["offers"]["promo_code"] == {"code": "BFCMSALE30", "discount_percent": 30,
                                               "message": "30% off code: BFCMSALE30"}
    assert product["brand"]["is_iherb_brand"] is True and product["website"] is None      # an iHerb brand links to iHerb
    assert [v["name"] for v in product["variants"]] == ["Product form", "Potency", "Package quantity"]
    assert product["certifications"][0]["documents"][0].startswith("https://cloudinary.images-iherb.com/")
    assert [(t["name"], t["rank"]) for t in product["health_topics"]] == [("Immune Support", 86), ("Common Cold & Flu", 130)]
    assert set(product["health_topics"][0]) == {"id", "name", "slug", "link", "rank"}


def test_new_out_of_stock_discontinued_and_unavailable_products(kinds):
    new = P.parse_product(kinds[2], US)
    assert new["availability"]["is_new"] is True and new["availability"]["back_in_stock_date"] == "2026-12-07"
    assert (new["rating"], new["reviews_count"], new["rankings"]) == (None, 0, [])
    out = P.parse_product(kinds[3], US)
    assert out["availability"]["is_in_stock"] is False and out["availability"]["is_available"] is False
    assert out["price"]["amount"] == 37.84
    gone = P.parse_product(kinds[4], US)
    assert gone["availability"]["is_discontinued"] is True
    assert gone["price"]["amount"] is None and gone["price"]["currency"] is None
    assert gone["reviews_count"] == 5151
    unavailable = P.parse_product(kinds[5], US)
    assert unavailable["availability"] == {"is_available": False, "is_in_stock": True, "is_discontinued": False,
                                           "is_new": False, "is_express_delivery": False, "back_in_stock_date": None}
    assert kinds[8] is None                                                     # an unknown id is a null row


def test_a_deal(kinds):
    product = P.parse_product(kinds[6], US)
    assert (product["price"]["amount"], product["price"]["list_amount"], product["price"]["discount_percent"]) == \
        (20.16, 33.6, 40)
    assert product["price"]["per_unit"] == "$8.54/fl oz"
    assert product["offers"]["type"] == "SuperSpecial"
    assert product["offers"]["special"] == {"discount_percent": 40, "price": 20.16, "is_shown_in_cart": False,
                                            "claimed_count": 26}
    assert product["flags"] == ["Deal"]


def test_values_the_page_does_not_show_are_returned_only_when_asked(kinds):
    hidden = P.parse_product(kinds[7], US)
    assert hidden["price"]["is_shown_in_cart"] is True
    assert (hidden["price"]["amount"], hidden["price"]["discount_percent"], hidden["price"]["message"]) == \
        (14.72, None, None)
    assert "in_cart_amount" not in hidden["price"]
    assert hidden["offers"]["special"] == {"discount_percent": None, "price": None, "is_shown_in_cart": True,
                                           "claimed_count": 139}
    assert "stock_quantity" not in hidden["availability"] and "expiry_date" not in hidden["availability"]
    assert "7.91" not in json.dumps(hidden)
    shown = P.parse_product(kinds[7], US, stock_quantity=True, expiry_date=True, in_cart_price=True)
    assert shown["price"]["amount"] == 14.72                                    # still the price the page prints
    assert (shown["price"]["in_cart_amount"], shown["price"]["in_cart_discount_percent"]) == (7.91, 46)
    assert shown["price"]["message"] == "Save 46% in Cart"
    assert shown["offers"]["special"]["price"] == 7.91
    assert shown["availability"]["stock_quantity"] == 3509 and shown["availability"]["expiry_date"] == "2026-12-21"
    plain = P.parse_product(kinds[0], US, stock_quantity=True, expiry_date=True, in_cart_price=True)
    assert plain["price"]["in_cart_amount"] is None and plain["availability"]["expiry_date"] == "2029-04-01"


def test_a_store_in_japanese_and_yen():
    row = fixture("products_japan.json")["data"]["products"][0]
    product = P.parse_product(row, Store("JP", "JPY", "ja-JP"))
    assert product["link"].startswith("https://jp.iherb.com/pr/")
    assert product["price"]["currency"] == "JPY" and isinstance(product["price"]["amount"], int)
    assert product["price"]["per_unit"].startswith("¥")
    assert "ソフトジェル" in product["name"]


def test_product_id_lookup():
    rows = P.parse_product_refs(fixture("products_by_code.json")["data"]["products"])
    assert rows[0]["id"] == 323 and rows[0]["product_code"] == "NOW-01652" and rows[1] is None


def test_brand():
    brand = P.parse_brand(fixture("brand_NOW.json")["data"]["brand"])
    assert (brand["code"], brand["name"], brand["slug"]) == ("NOW", "NOW Foods", "now-foods")
    assert brand["link"] == "https://www.iherb.com/c/now-foods"
    assert brand["website"] == "http://www.nowfoods.com/"
    assert brand["description"].startswith("NOW Foods makes magnesium glycinate")
    assert brand["is_iherb_brand"] is False
    assert brand["categories_count"] == len(brand["categories"]) == 467
    assert all(c["slug"] != "now-foods" for c in brand["categories"])
    assert {"id", "name", "slug", "link"} == set(brand["categories"][0])
    assert P.parse_brand(fixture("brand_not_found.json")["data"]["brand"])["code"] is None


def test_a_currency_priced_in_thousandths_keeps_its_third_decimal(kinds):
    row = copy.deepcopy(kinds[7])                       # the price kept for the cart, with a variant and a deal
    for key, value in (("list", 4.535), ("discount", 2.437), ("subscription", 4.082)):
        row["price"][key]["value"] = value
    row["discounts"]["special"]["discountPrice"] = 2.437
    option = row["productGroupings"][0]["productGroupingValues"][0]["product"]["price"]
    option["list"]["value"] = option["discount"]["value"] = 3.085
    product = P.parse_product(row, Store("KW", "KWD", "en-US"), in_cart_price=True)
    price = product["price"]
    assert (price["amount"], price["list_amount"], price["subscription_amount"], price["in_cart_amount"]) == \
        (4.535, 4.535, 4.082, 2.437)
    assert product["offers"]["special"]["price"] == 2.437
    assert product["variants"][0]["options"][0]["price"] == 3.085
    related = dict(fixture("related_323.json")["products"][0], listPriceAmount=9.015, discountedPriceAmount=7.665)
    assert (P.parse_catalog_product(related, "KWD")["price"], P.parse_catalog_product(related, "KWD")["list_price"]) == \
        (7.665, 9.015)
    assert P.parse_product(row, US, in_cart_price=True)["price"]["in_cart_amount"] == 2.44      # cents elsewhere


# ---- the catalog's JSON calls --------------------------------------------------------------

def test_suggestions():
    out = P.parse_suggestions(fixture("suggestions_vitam.json"), "USD")
    assert out["keywords"][0] == {"text": "vitamin d3 k2", "type": "keyword", "target": None, "link": None}
    assert len(out["keywords"]) == 10 and len(out["products"]) == 10
    product = out["products"][0]
    assert (product["id"], product["product_code"], product["price"], product["currency"]) == \
        (10056, "NOW-00369", 8.92, "USD")
    assert product["flags"] == ["Best seller"] and product["reviews_count"] == 83012
    assert product["promo_message"] is None
    assert "20% off code: BFCMSALE30" in [p["promo_message"] for p in out["products"]]
    assert P.parse_suggestions(fixture("suggestions_none.json"), "USD") == {"keywords": [], "products": []}


def test_related():
    rows = P.parse_related(fixture("related_323.json"), "USD")
    assert len(rows) == 15 and rows[0]["id"] == 8341 and rows[0]["brand"]["code"] == "NOW"
    assert rows[0]["link"].endswith("/8341") and rows[0]["rating"] == 4.8
    assert P.parse_related({"total": 0, "products": []}, "USD") == []


def test_filters_of_a_search():
    out = P.parse_filters(fixture("filters_search_vitamin_c.json"))
    assert out["total_count"] == 16524
    by_name = {f["name"]: f for f in out["filters"]}
    assert by_name["Sort"]["param"] == "sort"
    assert [o["value"] for o in by_name["Sort"]["options"]][:3] == ["featured", "relevance", "best_sellers"]
    assert by_name["Brands"]["param"] == "brand" and len(by_name["Brands"]["options"]) == 1099
    assert by_name["Brands"]["options"][0] == {"name": "100% PURE", "value": "URE", "count": 13}
    assert by_name["Special offers"]["options"][0]["value"] in ("trial", "deal", "discount")
    assert by_name["Product form"]["param"] == "attributes"
    assert by_name["Help With"]["param"] == "health_topic"
    assert by_name["Weight"]["param"] == "weight_range" and len(by_name["Weight"]["options"]) == 8
    root = by_name["Category"]["options"][0]
    assert root["name"] == "All Categories" and root["children"][0]["name"] == "Supplements"
    assert "Price" not in by_name                                  # price is asked by price_min / price_max
    assert P.filter_category(fixture("filters_search_vitamin_c.json")) == {"id": 1475, "name": "All Categories"}
    assert {"name": "4-star & up", "param": "rating", "values": ["4", "5"]} in out["popular_filters"]
    assert {"name": "iHerb Brands", "param": "offer", "values": ["iherb_brands"]} in out["popular_filters"]
    assert {"name": "In stock", "param": "in_stock", "values": ["true"]} in out["popular_filters"]
    assert {"name": "Subscribe & Save", "param": "offer", "values": ["subscribe_and_save"]} in out["popular_filters"]


def test_filters_of_a_category_a_brand_and_an_empty_search():
    category = fixture("filters_category_vitamins.json")
    assert P.filter_category(category) == {"id": 101072, "name": "Vitamins"}
    out = P.parse_filters(category)
    assert out["total_count"] == 4461
    assert "relevance" not in [o["value"] for o in out["filters"][0]["options"]]
    brand = P.parse_filters(fixture("filters_brand_now_foods.json"))
    assert "Brands" not in {f["name"] for f in brand["filters"]} and brand["total_count"] == 1406
    assert P.parse_filters(fixture("filters_search_no_result.json"))["total_count"] == 0


# ---- reviews -----------------------------------------------------------------------------

def test_reviews():
    rows, total = P.parse_reviews(fixture("reviews_323.json"))
    assert total == 78590 and len(rows) == 20
    first = rows[0]
    assert first["id"] == "b00c77eb-2043-4878-9166-907e54551c6a"
    assert first["title"] == "Great for overall health!" and first["text"].startswith("this is the best quality")
    assert first["rating"] == 5                                    # the site sends 50
    assert first["posted_at"] == "2025-02-26T06:41:54Z"
    assert (first["language"], first["country"]) == ("en-US", "AE")
    assert first["is_verified_purchase"] is True and first["helpful_votes"] == 0
    assert first["images"][0].endswith("/l.jpeg")
    assert first["reviewer"]["name"] == "Feli1ci" and first["reviewer"]["country"] == "United Arab Emirates"
    assert first["reviewer"]["link"] == "https://www.iherb.com/me/B873F0F421"
    assert first["reviewer"]["reviews_count"] == 8
    assert {r["rating"] for r in rows} <= {1, 2, 3, 4, 5}
    assert any(r["title"] is None for r in rows)                   # a review without a title


def test_reviews_with_photos_and_an_empty_list():
    rows, total = P.parse_reviews(fixture("reviews_323_images_translated.json"))
    assert total == 5022 and all(r["images"] for r in rows)
    assert P.parse_reviews(fixture("reviews_none.json")) == ([], 0)
    assert P.parse_reviews(None) == ([], 0)


def test_review_summary():
    out = P.parse_review_summary(fixture("review_summary_323.json"), fixture("review_digest_323.json"),
                                 fixture("review_tags_323.json"))
    assert (out["rating"], out["exact_rating"], out["ratings_count"]) == (4.8, 4.75, 86187)
    assert out["stars"][0] == {"stars": 5, "count": 72442, "percent": 84}
    assert sum(s["count"] for s in out["stars"]) == 86187
    assert out["languages"][0] == {"code": "en-US", "name": "English", "count": 16125}
    assert all(l["count"] for l in out["languages"]) and "all" not in [l["code"] for l in out["languages"]]
    assert out["summary"].startswith("Customers consistently praise")
    assert out["highlights"][0] == {"text": "Reasonable price", "is_positive": True}
    assert len(out["highlights"]) == 10
    assert out["top_positive_review"]["title"] == "Big bottle!" and out["top_positive_review"]["rating"] == 5
    assert out["top_positive_review"]["reviewer"]["name"] == "icarotwist"
    assert out["top_critical_review"]["rating"] == 1 and out["top_critical_review"]["posted_at"] == "2014-02-28T11:15:47Z"
    bare = P.parse_review_summary(fixture("review_summary_323.json"), None, None)
    assert bare["summary"] is None and bare["highlights"] == []
    assert P.parse_review_summary(None, None, None)["top_positive_review"] is None


# ---- questions and answers ---------------------------------------------------------------

def test_questions():
    rows, total = P.parse_questions(fixture("questions_323.json"))
    assert total == 145 and len(rows) == 10
    first = rows[0]
    assert first["id"] == "c737760c-f842-4491-b8ea-c9bb94af8ebb"
    assert first["text"] == "can you mention the capsule size?" and first["posted_at"] == "2024-07-18T05:42:18Z"
    assert first["answers_count"] == 12
    assert first["top_answer"]["is_best"] is True and first["top_answer"]["helpful_votes"] == 10
    assert first["author"]["name"] == "iHerb customer"
    assert P.parse_questions(fixture("questions_none.json")) == ([], 0)


def test_the_text_search_marks_are_removed():
    rows, total = P.parse_questions(fixture("questions_323_search_mercury.json"))
    assert total == 3 and all("<mark>" not in r["text"] for r in rows)
    assert "Mercury" in rows[1]["text"]
    assert P.clean_text("a <mark>b</mark>\r\n\r\n\r\n c &amp; d ") == "a b\n\nc & d"
    assert P.clean_text(None) is None and P.clean_text("  ") is None


def test_answers():
    rows, total = P.parse_answers(fixture("answers_5a7737a8.json"))
    assert total == 36 and len(rows) == 10
    assert rows[0]["is_best"] is True and rows[0]["helpful_votes"] == 31
    assert rows[0]["text"].startswith("After using the bottle") and "\n" in rows[0]["text"]
    assert rows[0]["author"]["name"] == "drShishonin" and rows[0]["author_type"] == "Customer"
    helpful, _ = P.parse_answers(fixture("answers_5a7737a8_helpful.json"))
    votes = [r["helpful_votes"] for r in helpful]
    assert votes == sorted(votes, reverse=True) and votes[0] == 130
    assert P.parse_answers(fixture("answers_unknown_question.json")) == ([], 0)


# ---- the brands page ---------------------------------------------------------------------

def test_brands_list():
    brands = P.parse_brands(fixture("brands_az.html.gz"))
    assert len(brands) == 1967 and len({b["slug"] for b in brands}) == 1967
    assert all(refs.resolve_brand(b["slug"]) == b["slug"] for b in brands)     # every slug is one brands/products takes
    assert brands[0] == {"name": "100% PURE", "slug": "100-pure", "link": "https://www.iherb.com/c/100-pure"}
    assert {"name": "NOW Foods", "slug": "now-foods", "link": "https://www.iherb.com/c/now-foods"} in brands
    assert brands[-1]["name"] == "ZUM"


def test_category_menu():
    menu = P.parse_category_menu(fixture("brands_az.html.gz"))
    assert [(d["id"], d["name"]) for d in menu] == [
        (1855, "Supplements"), (101046, "Sports"), (100477, "Bath"), (100483, "Beauty"), (2992, "Grocery"),
        (2203, "Home"), (2089, "Baby"), (2236, "Pets")]
    group = menu[0]["groups"][0]
    assert (group["name"], group["slug"], group["link"]) == ("Amino Acids", "amino-acids",
                                                             "https://www.iherb.com/c/amino-acids")
    assert group["categories"][0] == {"name": "Amino Acid Blends", "slug": "amino-acids-blends",
                                      "link": "https://www.iherb.com/c/amino-acids-blends"}
    assert sum(len(g["categories"]) + 1 for d in menu for g in d["groups"]) > 350
