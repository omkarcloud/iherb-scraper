"""Marshmallow request schemas for every /iherb/* route.

ONE param per input (never a sibling `url` / `id` pair):

    product    a product id (323), a product code (NOW-01652) OR an
               iherb.com product link
    products   up to 50 of those, comma-separated
    category   a category slug (omega-3-fish-oil) OR a category link; as a
               filter of a search also a category id (1855)
    brand      a brand slug (now-foods) OR a brand link; brands/details also
               takes the 3-letter brand code (NOW); as a filter of a list,
               brand codes
    question   a question id, as products/questions returns it

Every endpoint that reads the catalog takes the store: `country` (what
ships and what is in stock), `currency` and `language`, each one of the
site's own "Site preferences" lists (refs.py); the defaults are in config.
On the review endpoints `language` and `country` are filters instead: the
language a review is written in and the country of its writer.

The filter values of a list (brand codes, category ids, attribute ids,
health topic ids) come from products/filters, which lists every value the
site offers for a search or a category with its count.
"""
import re

from marshmallow import ValidationError, validates_schema

import config
from schema_fields import (BaseSchema, ChoiceField, CommaListField, CountryCodeField, CurrencyField, Flag,
                           LimitField, PageField, PositiveInt, Price, QueryField, RefField, StrippedString)
from iherb import refs
from scraper_utils.schema import max_length as _max_length

MAX_LIST_PAGE = 1000        # the largest list (Supplements, 24,745 products) is 516 pages; a page past the end is empty
MAX_REVIEW_PAGE = 500       # the site answers HTTP 400 from page 501 on: 10,000 reviews per set of filters
MAX_QUESTIONS_LIMIT = 100   # limit=200 is served as 100
MAX_ANSWERS_LIMIT = 50      # the largest size tested
MAX_QUESTION_PAGE = 500
MAX_FILTER_VALUES = 30
MAX_TEXT = 100

# A bare language picks the site's main variant of it.
_LANGUAGE_VARIANTS = {"en": "en-US", "es": "es-MX", "zh": "zh-CN", "pt": "pt-BR"}
_LANGUAGES = {code.lower(): code for code in refs.LANGUAGES}
for _code in sorted(refs.LANGUAGES):
    _LANGUAGE_VARIANTS.setdefault(_code.split("-")[0], _code)


# ---- fields ----------------------------------------------------------------------------

class ProductRefField(RefField):
    resolver = staticmethod(refs.resolve_product)


class ProductsRefField(RefField):
    """'323, NOW-01652, <link>' -> the product references, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_products)


class CategoryRefField(RefField):
    resolver = staticmethod(refs.resolve_category)


class CategoryFilterField(RefField):
    resolver = staticmethod(refs.resolve_category_filter)


class BrandRefField(RefField):
    resolver = staticmethod(refs.resolve_brand)


class BrandOrCodeField(RefField):
    resolver = staticmethod(refs.resolve_brand_or_code)


class QuestionRefField(RefField):
    resolver = staticmethod(refs.resolve_question)


class StoreCountryField(CountryCodeField):
    """A country the site has a store for (its own list); the default when left out or empty."""

    def __init__(self, **kwargs):
        kwargs.setdefault("load_default", config.IHERB_DEFAULT_COUNTRY)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return config.IHERB_DEFAULT_COUNTRY
        if value not in refs.COUNTRIES:
            raise ValidationError(f"iHerb has no store for {value}.")
        return value


class StoreCurrencyField(CurrencyField):
    """A currency the site prices in (its own list); the default when left out or empty."""

    def __init__(self, **kwargs):
        kwargs.setdefault("load_default", config.IHERB_DEFAULT_CURRENCY)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return config.IHERB_DEFAULT_CURRENCY
        if value not in refs.CURRENCIES:
            raise ValidationError(f"iHerb does not price in {value}. One of: {', '.join(sorted(refs.CURRENCIES))}.")
        return value


class SiteLanguageField(StrippedString):
    """One of the site's languages: 'en-US', 'ja-JP', or a bare 'ja'. Its
    `default` (None = no default) also stands for an empty value."""

    def __init__(self, default=None, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", default)
        super().__init__(**kwargs)
        self._default = default

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return self._default
        key = value.replace("_", "-").lower()
        code = _LANGUAGES.get(key) or _LANGUAGE_VARIANTS.get(key)
        if code is None:
            raise ValidationError(f"Must be one of the site's languages: {', '.join(sorted(refs.LANGUAGES))}.")
        return code


class CodeListField(CommaListField):
    """Comma-separated values that each match `pattern` (brand codes, ids)."""

    def __init__(self, pattern, message, upper=False, **kwargs):
        kwargs.setdefault("max_items", MAX_FILTER_VALUES)
        super().__init__(upper=upper, **kwargs)
        self._pattern = re.compile(pattern)
        self._message = message

    def _deserialize(self, value, attr, data, **kwargs):
        items = super()._deserialize(value, attr, data, **kwargs)
        for item in items or []:
            if not self._pattern.match(item):
                raise ValidationError(f"'{item}': {self._message}")
        return items


def _brand_codes(description):
    return CodeListField(r"^[A-Z]{3}$", "a brand code is 3 letters (NOW, CGN); products/filters lists them.",
                         upper=True, metadata={"description": description})


def _ids(description):
    return CodeListField(r"^[0-9]{1,9}$", "must be a number; products/filters lists the values.",
                         metadata={"description": description})


# ---- the store, and the filters every list shares --------------------------------------

class StoreSchema(BaseSchema):
    country = StoreCountryField(metadata={
        "description": "store country, 2-letter code: decides what ships and the stock (default US)"})
    currency = StoreCurrencyField(metadata={"description": "currency of the prices, 3-letter code (default USD)"})
    language = SiteLanguageField(default=config.IHERB_DEFAULT_LANGUAGE, metadata={
        "description": "language of names and texts: en-US, es-MX, ja-JP, de-DE, ... (default en-US)"})


class _ListSchema(StoreSchema):
    """Paging and the filters every list page takes."""
    page = PageField(max_page=MAX_LIST_PAGE, metadata={"description": "page number, 48 products a page"})
    rating = CommaListField(allowed=["1", "2", "3", "4", "5"], metadata={
        "description": "star ratings to keep, comma-separated: 4,5 = four stars and up"})
    price_min = Price(metadata={"description": "lowest price, in the request's currency"})
    price_max = Price(metadata={"description": "highest price, in the request's currency"})
    in_stock = Flag(metadata={"description": "true = only products in stock"})
    offer = ChoiceField(refs.OFFERS, metadata={
        "description": "one special offer: trial, deal, discount, subscribe_and_save, iherb_brands"})
    itested = Flag(metadata={"description": "true = only products in the site's iTested lab programme"})
    only_at_iherb = Flag(metadata={"description": "true = only products sold nowhere else"})
    shipping_saver = Flag(metadata={"description": "true = only Shipping Saver products"})
    weight_range = ChoiceField(list(refs.WEIGHT_RANGES), metadata={
        "description": "one of the site's eight weight ranges, 1 (lightest) to 8 (heaviest)"})
    search_within = StrippedString(load_default=None, validate=_max_length(MAX_TEXT), metadata={
        "description": "a second keyword the listed products must also match"})

    @validates_schema
    def _price_order(self, data, **kwargs):
        low, high = data.get("price_min"), data.get("price_max")
        if low is not None and high is not None and low > high:
            raise ValidationError("price_min is above price_max.", "price_min")


class _FacetSchema(_ListSchema):
    """The two filters whose values the site ignores when it does not know
    them (it answers the unfiltered list): the endpoints check them against
    the list's own filter values, so they are on the lists that have a
    filters call (a search, a category, a brand)."""
    health_topic = _ids("health topic ids, comma-separated (Immune Support = 105815)")
    attributes = _ids("attribute value ids, comma-separated: form, diet, flavor, gender, ... (Tablet = 32410). "
                      "Values of one attribute widen the list, values of different attributes narrow it")


# ---- products --------------------------------------------------------------------------

class SearchSchema(_FacetSchema):
    query = QueryField(metadata={"description": "keywords, or a UPC (733739016522)"})
    sort = ChoiceField(refs.SORTS, metadata={
        "description": "featured (default), relevance, best_sellers, top_rated, most_rated, price_low_to_high, "
                       "price_high_to_low, newest, heaviest, lightest, highest_discount"})
    brand = _brand_codes("brand codes to keep, comma-separated (NOW,CGN)")
    category = CategoryFilterField(required=False, load_default=None, metadata={
        "description": "a category to search in: its id (1855), its slug (supplements) or its link"})


class ProductSchema(StoreSchema):
    product = ProductRefField(metadata={
        "description": "product id (323), product code (NOW-01652) or an iherb.com product link"})


class BulkSchema(StoreSchema):
    products = ProductsRefField(metadata={
        "description": f"up to {refs.MAX_BULK_PRODUCTS} product ids, product codes or product links, comma-separated"})


class ReviewsSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "product id (323), product code (NOW-01652) or an iherb.com product link"})
    page = PageField(max_page=MAX_REVIEW_PAGE, metadata={
        "description": "page number, 20 reviews a page, 500 pages at most for one set of filters"})
    sort = ChoiceField(refs.REVIEW_SORTS, load_default=refs.REVIEW_SORTS["relevant"], metadata={
        "description": "relevant (default), newest, oldest, helpful, highest_rating, lowest_rating"})
    rating = PositiveInt(max_value=5, metadata={"description": "only reviews with this many stars, 1 to 5"})
    language = SiteLanguageField(metadata={
        "description": "only reviews written in this language: en-US, ru-RU, ja-JP, ... (default: every language)"})
    country = CountryCodeField(metadata={"description": "only reviews from this country, 2-letter code"})
    translate = Flag(load_default=False, metadata={
        "description": "true = also reviews the site has translated into `language`, in that language"})
    with_images = Flag(load_default=False, metadata={"description": "true = only reviews with photos"})
    query = StrippedString(load_default=None, validate=_max_length(MAX_TEXT), metadata={
        "description": "only reviews that contain these words"})

    @validates_schema
    def _translate_needs_language(self, data, **kwargs):
        if data.get("translate") and not data.get("language"):
            raise ValidationError("translate=true needs a language to translate into.", "translate")


class ReviewSummarySchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "product id (323), product code (NOW-01652) or an iherb.com product link"})
    language = SiteLanguageField(default=config.IHERB_DEFAULT_LANGUAGE, metadata={
        "description": "language of the written summary and the highlights (default en-US)"})


class QuestionsSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "product id (323), product code (NOW-01652) or an iherb.com product link"})
    page = PageField(max_page=MAX_QUESTION_PAGE, metadata={"description": "page number"})
    limit = LimitField(default=20, max_size=MAX_QUESTIONS_LIMIT, metadata={
        "description": "questions a page, up to 100 (default 20)"})
    sort = ChoiceField(refs.QUESTION_SORTS, load_default=refs.QUESTION_SORTS["relevant"], metadata={
        "description": "relevant (default), newly_answered, helpful, newest, oldest"})
    topic = ChoiceField(refs.QUESTION_TOPICS, metadata={
        "description": "only questions about: specifications, brand, ingredients, usage, delivery, other"})
    language = SiteLanguageField(default=config.IHERB_DEFAULT_LANGUAGE, metadata={
        "description": "language the questions are written in (default en-US)"})
    query = StrippedString(load_default=None, validate=_max_length(MAX_TEXT), metadata={
        "description": "only questions that contain these words"})


class AnswersSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "product id (323), product code (NOW-01652) or an iherb.com product link"})
    question = QuestionRefField(metadata={"description": "question id, as products/questions returns it"})
    page = PageField(max_page=MAX_QUESTION_PAGE, metadata={"description": "page number"})
    limit = LimitField(default=20, max_size=MAX_ANSWERS_LIMIT, metadata={
        "description": "answers a page, up to 50 (default 20)"})
    sort = ChoiceField(refs.ANSWER_SORTS, load_default=refs.ANSWER_SORTS["best"], metadata={
        "description": "best (default: the best answer first), helpful, newest, oldest"})


class SuggestionsSchema(StoreSchema):
    query = QueryField(max_length=MAX_TEXT, metadata={"description": "the start of a search (vitam)"})


class FiltersSchema(_FacetSchema):
    class Meta(BaseSchema.Meta):
        exclude = ("page",)     # the filters of a list are the same on every page of it

    query = StrippedString(load_default=None, validate=_max_length(200), metadata={
        "description": "keywords: the filters of this search. Give `query` or `category`"})
    category = CategoryRefField(required=False, load_default=None, metadata={
        "description": "a category, health topic or brand slug (vitamins) or its link: the filters of that list"})
    brand = _brand_codes("brand codes already chosen, comma-separated: the counts are then of that selection")
    subcategory = _ids("category ids already chosen, comma-separated")

    @validates_schema
    def _one_list(self, data, **kwargs):
        if bool(data.get("query")) == bool(data.get("category")):
            raise ValidationError("Give `query` (the filters of a search) or `category` (the filters of a "
                                  "list page), one of the two.", "query")


class DealsSchema(_ListSchema):
    type = ChoiceField(list(refs.DEAL_LISTS), load_default="deals", metadata={
        "description": "deals (default: the Specials page), new (new products) or trial (trial prices)"})
    sort = ChoiceField(refs.LIST_SORTS, metadata={
        "description": "featured, best_sellers (default), top_rated, most_rated, price_low_to_high, "
                       "price_high_to_low, newest, heaviest, lightest, highest_discount"})
    brand = _brand_codes("brand codes to keep, comma-separated (NOW,CGN)")
    category = CategoryFilterField(required=False, load_default=None, metadata={
        "description": "a category to keep: its id (1855), its slug (supplements) or its link"})


# ---- categories and brands -------------------------------------------------------------

class CategoryProductsSchema(_FacetSchema):
    category = CategoryRefField(metadata={
        "description": "category or health topic slug (omega-3-fish-oil, immune-support) or its iherb.com link"})
    sort = ChoiceField(refs.LIST_SORTS, metadata={
        "description": "featured (default), best_sellers, top_rated, most_rated, price_low_to_high, "
                       "price_high_to_low, newest, heaviest, lightest, highest_discount"})
    brand = _brand_codes("brand codes to keep, comma-separated (NOW,CGN)")
    subcategory = _ids("ids of categories under this one to keep, comma-separated (products/filters lists them)")


class BrandProductsSchema(_FacetSchema):
    brand = BrandRefField(metadata={"description": "brand slug (now-foods) or its iherb.com link"})
    sort = ChoiceField(refs.LIST_SORTS, metadata={
        "description": "featured (default), best_sellers, top_rated, most_rated, price_low_to_high, "
                       "price_high_to_low, newest, heaviest, lightest, highest_discount"})
    category = CategoryFilterField(required=False, load_default=None, metadata={
        "description": "a category to keep: its id (1855), its slug (supplements) or its link"})


class BrandSchema(StoreSchema):
    brand = BrandOrCodeField(metadata={
        "description": "3-letter brand code in upper case (NOW), brand slug (now-foods) or its iherb.com link"})


class CatalogListSchema(StoreSchema):
    """categories/list and brands/list: the store alone."""
