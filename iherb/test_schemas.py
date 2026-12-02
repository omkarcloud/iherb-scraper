"""Offline tests for the /iherb/* request schemas.

    python -m pytest iherb/test_schemas.py -q
"""
import os
import sys

import pytest
from marshmallow import ValidationError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iherb import refs, schemas  # noqa: E402

LINK = "https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323"
STORE = {"country": "US", "currency": "USD", "language": "en-US"}
QUESTION = "5a7737a8-4e1f-4d44-bc48-9c49db8276a4"


def message(schema, query, field):
    with pytest.raises(ValidationError) as caught:
        schema().load(query)
    assert field in caught.value.messages, caught.value.messages
    return " ".join(caught.value.messages[field])


# ---- the store -------------------------------------------------------------------------

def test_the_store_defaults_and_its_accepted_forms():
    assert schemas.StoreSchema().load({}) == STORE
    assert schemas.StoreSchema().load({"country": "jp", "currency": "jpy", "language": "JA-jp"}) == \
        {"country": "JP", "currency": "JPY", "language": "ja-JP"}
    assert schemas.StoreSchema().load({"country": "", "currency": "", "language": ""}) == STORE
    assert schemas.StoreSchema().load({"language": "es"})["language"] == "es-MX"
    assert schemas.StoreSchema().load({"language": "de"})["language"] == "de-DE"
    assert schemas.StoreSchema().load({"language": "zh_tw"})["language"] == "zh-TW"


def test_the_store_rejects_what_the_site_does_not_have():
    assert "no store for KP" in message(schemas.StoreSchema, {"country": "KP"}, "country")
    assert "ISO country code" in message(schemas.StoreSchema, {"country": "ZZ"}, "country")
    assert "does not price in XXX" in message(schemas.StoreSchema, {"currency": "XXX"}, "currency")
    assert "ISO currency code" in message(schemas.StoreSchema, {"currency": "dollars"}, "currency")
    assert "site's languages" in message(schemas.StoreSchema, {"language": "klingon"}, "language")
    with pytest.raises(ValidationError):
        schemas.StoreSchema().load({"locale": "en-US"})          # an unknown param is refused


# ---- products/search and the list filters ----------------------------------------------

def test_search_schema_defaults():
    loaded = schemas.SearchSchema().load({"query": "  vitamin   c "})
    assert loaded["query"] == "vitamin c" and loaded["page"] == 1
    assert loaded["sort"] is None and loaded["brand"] is None and loaded["category"] is None
    assert {k: loaded[k] for k in STORE} == STORE
    assert message(schemas.SearchSchema, {}, "query")


def test_search_schema_filters():
    loaded = schemas.SearchSchema().load({
        "query": "vitamin c", "page": "3", "sort": "Price_Low_To_High", "brand": "now, cgn,NOW", "category": "1855",
        "rating": "4,5", "price_min": "5", "price_max": "12.5", "in_stock": "true", "offer": "deal",
        "itested": "1", "only_at_iherb": "no", "shipping_saver": "yes", "health_topic": "105815",
        "attributes": "32410, 45192", "weight_range": "7", "search_within": "zinc"})
    assert loaded["sort"] == "4" and loaded["page"] == 3
    assert loaded["brand"] == ["NOW", "CGN"]
    assert loaded["category"] == ("id", "1855")
    assert loaded["rating"] == ["4", "5"]
    assert (loaded["price_min"], loaded["price_max"]) == (5.0, 12.5)
    assert (loaded["in_stock"], loaded["itested"], loaded["only_at_iherb"], loaded["shipping_saver"]) == \
        (True, True, False, True)
    assert loaded["offer"] == "6" and loaded["weight_range"] == "7"
    assert loaded["health_topic"] == ["105815"] and loaded["attributes"] == ["32410", "45192"]
    assert loaded["search_within"] == "zinc"
    assert schemas.SearchSchema().load({"query": "x", "category": "https://www.iherb.com/c/Vitamins"})["category"] == \
        ("slug", "vitamins")


@pytest.mark.parametrize("sort,token", list(refs.SORTS.items()))
def test_every_sort_of_a_search(sort, token):
    assert schemas.SearchSchema().load({"query": "x", "sort": sort})["sort"] == token


@pytest.mark.parametrize("query,field,words", [
    ({"query": "x", "sort": "cheapest"}, "sort", "Must be one of"),
    ({"query": "x", "brand": "NOWFOODS"}, "brand", "3 letters"),
    ({"query": "x", "rating": "6"}, "rating", "not one of"),
    ({"query": "x", "attributes": "tablet"}, "attributes", "must be a number"),
    ({"query": "x", "health_topic": "immune"}, "health_topic", "must be a number"),
    ({"query": "x", "offer": "clearance"}, "offer", "Must be one of"),
    ({"query": "x", "weight_range": "9"}, "weight_range", "Must be one of"),
    ({"query": "x", "price_min": "-1"}, "price_min", ""),
    ({"query": "x", "price_min": "9", "price_max": "2"}, "price_min", "above price_max"),
    ({"query": "x", "in_stock": "maybe"}, "in_stock", "true or false"),
    ({"query": "x", "page": "0"}, "page", ""),
    ({"query": "x", "page": "1001"}, "page", ""),
    ({"query": "x", "category": "Not A Slug!"}, "category", "category id"),
    ({"query": ""}, "query", ""),
])
def test_search_schema_rejects(query, field, words):
    assert words in message(schemas.SearchSchema, query, field)


def test_list_schemas_of_a_category_a_brand_and_the_deals():
    loaded = schemas.CategoryProductsSchema().load({"category": "https://www.iherb.com/c/omega-3-fish-oil",
                                                    "subcategory": "1754,1774", "brand": "now"})
    assert loaded["category"] == "omega-3-fish-oil" and loaded["subcategory"] == ["1754", "1774"]
    assert loaded["brand"] == ["NOW"]
    assert "Must be one of" in message(schemas.CategoryProductsSchema, {"category": "vitamins", "sort": "relevance"},
                                       "sort")
    assert message(schemas.CategoryProductsSchema, {}, "category")
    brand = schemas.BrandProductsSchema().load({"brand": "https://kr.iherb.com/c/now-foods", "category": "supplements"})
    assert brand["brand"] == "now-foods" and brand["category"] == ("slug", "supplements")
    with pytest.raises(ValidationError):
        schemas.BrandProductsSchema().load({"brand": "now-foods", "subcategory": "1"})
    deals = schemas.DealsSchema().load({})
    assert deals["type"] == "deals" and deals["sort"] is None
    assert schemas.DealsSchema().load({"type": "NEW", "sort": "newest"})["type"] == "new"
    assert "Must be one of" in message(schemas.DealsSchema, {"type": "clearance"}, "type")
    with pytest.raises(ValidationError):
        schemas.DealsSchema().load({"attributes": "32410"})      # no filters call behind the deals lists


# ---- one product -------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [("323", ("id", 323)), (LINK, ("id", 323)), ("now-01652", ("code", "NOW-01652"))])
def test_product_schema_takes_an_id_a_code_or_a_link(value, expected):
    assert schemas.ProductSchema().load({"product": value}) == {**STORE, "product": expected}


@pytest.mark.parametrize("value", ["", "fish oil", "https://www.amazon.com/dp/B000", "https://www.iherb.com/c/vitamins"])
def test_product_schema_rejects(value):
    assert message(schemas.ProductSchema, {"product": value}, "product")


def test_product_schema_rejects_sibling_params():
    with pytest.raises(ValidationError):
        schemas.ProductSchema().load({"product": "323", "id": "323"})
    with pytest.raises(ValidationError):
        schemas.ProductSchema().load({"product": "323", "url": LINK})


def test_bulk_schema():
    loaded = schemas.BulkSchema().load({"products": f"323, NOW-01652 ,{LINK}"})
    assert loaded["products"] == [("id", 323), ("code", "NOW-01652")]
    assert "At most 50" in message(schemas.BulkSchema, {"products": ",".join(str(n) for n in range(1, 52))}, "products")
    assert message(schemas.BulkSchema, {"products": "323,abc"}, "products")
    assert message(schemas.BulkSchema, {}, "products")


# ---- reviews and questions ---------------------------------------------------------------

def test_reviews_schema():
    loaded = schemas.ReviewsSchema().load({"product": "323"})
    assert loaded == {"product": ("id", 323), "page": 1, "sort": 6, "rating": None, "language": None,
                      "country": None, "translate": False, "with_images": False, "query": None}
    loaded = schemas.ReviewsSchema().load({"product": "323", "page": "500", "sort": "lowest_rating", "rating": "1",
                                           "language": "ru", "country": "kz", "translate": "true",
                                           "with_images": "1", "query": " fishy  taste "})
    assert (loaded["sort"], loaded["rating"], loaded["language"], loaded["country"]) == (5, 1, "ru-RU", "KZ")
    assert loaded["translate"] is True and loaded["with_images"] is True and loaded["query"] == "fishy taste"


@pytest.mark.parametrize("sort,token", list(refs.REVIEW_SORTS.items()))
def test_every_review_sort(sort, token):
    assert schemas.ReviewsSchema().load({"product": "323", "sort": sort})["sort"] == token


@pytest.mark.parametrize("query,field,words", [
    ({"product": "323", "page": "501"}, "page", ""),
    ({"product": "323", "sort": "best"}, "sort", "Must be one of"),
    ({"product": "323", "rating": "6"}, "rating", ""),
    ({"product": "323", "rating": "0"}, "rating", ""),
    ({"product": "323", "translate": "true"}, "translate", "needs a language"),
    ({"product": "323", "language": "xx-XX"}, "language", "site's languages"),
    ({"product": "323", "country": "ZZ"}, "country", "ISO country code"),
    ({"product": "323", "query": "x" * 101}, "query", ""),
])
def test_reviews_schema_rejects(query, field, words):
    assert words in message(schemas.ReviewsSchema, query, field)


def test_review_summary_schema():
    assert schemas.ReviewSummarySchema().load({"product": LINK}) == {"product": ("id", 323), "language": "en-US"}
    assert schemas.ReviewSummarySchema().load({"product": "323", "language": "ja"})["language"] == "ja-JP"


def test_questions_schema():
    loaded = schemas.QuestionsSchema().load({"product": "323"})
    assert loaded == {"product": ("id", 323), "page": 1, "limit": 20, "sort": 5, "topic": None,
                      "language": "en-US", "query": None}
    loaded = schemas.QuestionsSchema().load({"product": "323", "limit": "100", "sort": "newly_answered",
                                             "topic": "Ingredients", "language": "ru-RU", "query": "mercury"})
    assert (loaded["limit"], loaded["sort"], loaded["topic"]) == (100, 4, 3)
    assert message(schemas.QuestionsSchema, {"product": "323", "limit": "101"}, "limit")
    assert "Must be one of" in message(schemas.QuestionsSchema, {"product": "323", "topic": "price"}, "topic")


def test_answers_schema():
    loaded = schemas.AnswersSchema().load({"product": "323", "question": QUESTION.upper()})
    assert loaded == {"product": ("id", 323), "question": QUESTION, "page": 1, "limit": 20, "sort": 4}
    assert schemas.AnswersSchema().load({"product": "323", "question": QUESTION, "sort": "helpful"})["sort"] == 1
    assert "question id" in message(schemas.AnswersSchema, {"product": "323", "question": "abc"}, "question")
    assert message(schemas.AnswersSchema, {"product": "323", "question": QUESTION, "limit": "51"}, "limit")
    assert message(schemas.AnswersSchema, {"product": "323"}, "question")


# ---- suggestions, filters, brands ---------------------------------------------------------

def test_suggestions_schema():
    assert schemas.SuggestionsSchema().load({"query": "vitam"}) == {**STORE, "query": "vitam"}
    assert message(schemas.SuggestionsSchema, {"query": ""}, "query")
    assert message(schemas.SuggestionsSchema, {"query": "x" * 101}, "query")


def test_filters_schema_takes_a_search_or_a_list():
    assert schemas.FiltersSchema().load({"query": "vitamin c"})["category"] is None
    loaded = schemas.FiltersSchema().load({"category": "https://www.iherb.com/c/vitamins", "brand": "now",
                                           "subcategory": "1754"})
    assert (loaded["category"], loaded["brand"], loaded["subcategory"]) == ("vitamins", ["NOW"], ["1754"])
    assert "one of the two" in message(schemas.FiltersSchema, {}, "query")
    assert "page" not in schemas.FiltersSchema().fields          # the filters are the same on every page
    with pytest.raises(ValidationError):
        schemas.FiltersSchema().load({"query": "x", "page": "2"})
    assert "one of the two" in message(schemas.FiltersSchema, {"query": "x", "category": "vitamins"}, "query")


def test_brand_schema_takes_a_code_a_slug_or_a_link():
    assert schemas.BrandSchema().load({"brand": "NOW"})["brand"] == ("code", "NOW")
    assert schemas.BrandSchema().load({"brand": "now-foods"})["brand"] == ("slug", "now-foods")
    assert schemas.BrandSchema().load({"brand": "https://www.iherb.com/c/now-foods"})["brand"] == ("slug", "now-foods")
    assert "brand code" in message(schemas.BrandSchema, {"brand": "Not A Brand!"}, "brand")
    assert message(schemas.BrandSchema, {}, "brand")


def test_catalog_list_schema_is_the_store_alone():
    assert schemas.CatalogListSchema().load({}) == STORE
    with pytest.raises(ValidationError):
        schemas.CatalogListSchema().load({"page": "2"})


def test_every_field_says_what_it_takes():
    for name in dir(schemas):
        cls = getattr(schemas, name)
        if isinstance(cls, type) and issubclass(cls, schemas.BaseSchema) and cls is not schemas.BaseSchema:
            for field_name, field in cls().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name} has no description"
