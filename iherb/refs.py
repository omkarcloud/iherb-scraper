"""Reference resolvers, link builders and the choice tables for /iherb/*.

ONE param per input: `product` accepts a product id, a product code OR any
iherb.com product link; `category` a category slug OR a category link (the
search filter also takes a category id); `brand` a brand slug, a brand link
OR a 3-letter brand code. Resolvers raise ValueError with a user-facing
message (RefField turns it into a 400).

Identifier shapes (www.iherb.com, 2026-12-02):
  * product   the number at the end of a product link
              (/pr/<slug>/<id>; the slug is not needed, the site redirects
              to the right one) and of a reviews link (/r/<slug>/<id>).
              Every product also has a product code, three letters, a dash
              and five digits (NOW-01652), printed on its page; the site's
              data call takes it with or without the dash, upper case only.
  * category  the slug of a list page (/c/<slug>): a department
              (supplements), a category (omega-3-fish-oil), a health topic
              (immune-support). Each also has a number (1855), which is
              what the list pages' own filter links carry.
  * brand     a brand is a list page too (/c/now-foods), and has a
              3-letter code (NOW) that product rows and the brand filter
              carry.
  * question  a UUID (5a7737a8-4e1f-4d44-bc48-9c49db8276a4).

The site is one catalog sold as a store per country: the country decides
what ships and the stock, the currency and the language are free choices.
The three tables below are the site's own "Site preferences" lists
(GET /pro/countryselection/, 2026-12-02).
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www.iherb.com"
DOMAIN = "iherb.com"
CATALOG_API = "https://catalog.app.iherb.com"
GRAPHQL_API = "https://graphql-catalog.app.iherb.com/"
IMAGES = "https://cloudinary.images-iherb.com/image/upload/f_auto,q_auto:eco/images"

DEFAULT_COUNTRY, DEFAULT_CURRENCY, DEFAULT_LANGUAGE = "US", "USD", "en-US"

COUNTRIES = frozenset("""
    AD AE AG AI AL AM AO AR AT AU AW AZ BA BB BD BE BF BG BH BI BJ BM BN BO BQ BR BS BT BW BY BZ CA CG CH CI CK CL
    CM CN CO CR CV CY CZ DE DJ DK DM DO DZ EC EE EG ES FI FJ FK FO FR GA GB GD GE GF GG GH GI GL GM GN GP GR GT GU
    GY HK HN HR HT HU ID IE IL IM IN IS IT JE JM JO JP KE KG KH KI KN KR KW KY KZ LB LC LK LT LU LV MA MC MD ME MG
    MK ML MN MO MP MQ MT MU MV MW MX MY MZ NA NC NG NI NL NO NP NZ OM PA PE PF PG PH PK PL PT PY QA RO RS RU RW SA
    SB SC SE SG SH SI SK SM SN SR ST SV SX SZ TC TG TH TJ TN TO TR TT TW TZ UA UG US UY UZ VC VE VG VN VU WS YE ZA
    ZM ZW
""".split())

LANGUAGES = frozenset("""
    ar-SA az-AZ bg-BG bs-BA cs-CZ da-DK de-DE el-GR en-GB en-US es-ES es-MX et-EE fa-IR fi-FI fr-FR he-IL hi-IN
    hr-HR hu-HU hy-AM id-ID it-IT ja-JP ka-GE kk-KZ ko-KR lt-LT lv-LV ms-MY nl-NL no-NO pl-PL pt-BR pt-PT ro-RO
    ru-RU sk-SK sl-SI sv-SE th-TH tr-TR uk-UA zh-CN zh-HK zh-TW
""".split())

CURRENCIES = frozenset("""
    AED AMD AUD AZN BAM BHD BND BRL BYN CAD CHF CLP CNY COP CZK DJF DKK DZD EGP EUR FJD FKP GBP GEL GHS GIP GNF
    HKD HUF IDR ILS INR ISK JOD JPY KGS KHR KRW KWD KYD KZT MAD MDL MKD MOP MVR MWK MXN MYR NGN NOK NPR NZD OMR
    PEN PHP PKR PLN QAR RON RSD RUB RWF SAR SEK SGD SHP STN SZL THB TOP TRY TWD UAH UGX USD UZS VND XAF XCD ZAR
""".split())

# Currencies the site prices with three decimals: a price text's last mark
# is read as the decimal one when this many digits follow it.
THREE_DECIMAL_CURRENCIES = frozenset({"BHD", "JOD", "KWD", "OMR"})

# ---- choice tables (public value -> the site's own token) ----------------------------
# The `sr` values of the sort menu of a search page; a category, brand or
# deals page has the same menu without "relevance". 5, 8 and 9 answer 404,
# 11 answers 500 (2026-12-02).
SORTS = {
    "featured": "13", "relevance": "0", "best_sellers": "2", "top_rated": "1", "most_rated": "12",
    "price_low_to_high": "4", "price_high_to_low": "3", "newest": "10", "heaviest": "6", "lightest": "7",
    "highest_discount": "14",
}
LIST_SORTS = {name: token for name, token in SORTS.items() if name != "relevance"}
# `specialtyFilters`: the "Special offers" block and the Subscribe & Save / iHerb Brands boxes.
OFFERS = {"trial": "1", "deal": "6", "iherb_brands": "7", "discount": "11", "subscribe_and_save": "13"}
# `weightFilters`: the Weight block's eight ranges, lightest first (the
# labels follow the visitor's units: 0 - 0.2 kg ... 4 kg +).
WEIGHT_RANGES = tuple(str(n) for n in range(1, 9))
# /deals, /new-products and /trial-pricing: the three lists that are not a category.
DEAL_LISTS = {"deals": "/deals", "new": "/new-products", "trial": "/trial-pricing"}

# Reviews: `sortId`. The page's menu offers the first three; 3, 4 and 5 are
# accepted too (rows checked 2026-12-02), 0 and 7 answer 400.
REVIEW_SORTS = {"relevant": 6, "newest": 2, "helpful": 1, "oldest": 3, "highest_rating": 4, "lowest_rating": 5}
# Questions: GET /ugc/api/question/sorter/v2 and /ugc/api/question/category.
QUESTION_SORTS = {"relevant": 5, "newly_answered": 4, "helpful": 1, "newest": 2, "oldest": 3}
QUESTION_TOPICS = {"specifications": 1, "brand": 2, "ingredients": 3, "usage": 4, "delivery": 5, "other": 6}
# Answers of one question: 4 is the page's own order (the best answer first).
ANSWER_SORTS = {"best": 4, "helpful": 1, "newest": 2, "oldest": 3}

MAX_BULK_PRODUCTS = 50      # the data call takes 200 ids, but the full selection fails on and off from 100 up (2026-12-02)

PRODUCT_ID_RE = re.compile(r"^[0-9]{1,9}$")
PRODUCT_CODE_RE = re.compile(r"^([A-Za-z]{3})-?([0-9]{5})$")
BRAND_CODE_RE = re.compile(r"^[A-Z]{3}$")
SLUG_RE = re.compile(r"^[^\W_](?:[^\W_]|-){0,119}$")     # letters, digits and dashes; a few slugs carry a letter outside ASCII (café-bustelo)
CATEGORY_ID_RE = re.compile(r"^[0-9]{1,9}$")
QUESTION_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PRODUCT_PATH_RE = re.compile(r"^/(?:pr|r)/(?:[^/]+/)?([0-9]{1,9})/?$")
_LIST_PATH_RE = re.compile(r"^/c/([^/]+)/?$")
_BRAND_PATH_RE = re.compile(r"^/([a-z0-9][a-z0-9-]*)/?$")

_PRODUCT_HELP = ("Must be a product id (323), a product code (NOW-01652) or an iherb.com product link "
                 "(https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323).")
_CATEGORY_HELP = ("Must be a category slug (omega-3-fish-oil) or an iherb.com category link "
                  "(https://www.iherb.com/c/omega-3-fish-oil).")
_BRAND_HELP = "Must be a brand slug (now-foods) or an iherb.com brand link (https://www.iherb.com/c/now-foods)."
_QUESTION_HELP = "Must be a question id (5a7737a8-4e1f-4d44-bc48-9c49db8276a4), as products/questions returns it."


# ---- links -----------------------------------------------------------------------------

def _site_path(value):
    """The path of an iherb.com link (any country host) or of a bare site
    path; None when the value is neither. A link to another site raises
    ValueError."""
    if value.startswith("/") and not value.startswith("//"):
        return unquote(value.split("?", 1)[0].split("#", 1)[0])
    lowered = value.lower()
    if not lowered.startswith(("http://", "https://", "//")):
        if not re.match(r"^([a-z0-9-]+\.)*iherb\.com/", lowered):
            return None
        value = "https://" + value
    elif value.startswith("//"):
        value = "https:" + value
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host != DOMAIN and not host.endswith("." + DOMAIN):
        raise ValueError("That link is not an iherb.com link.")
    return unquote(parsed.path or "/")


def product_link(product_id, host=SITE):
    """A product's link by its id alone (the site redirects it to the full one)."""
    return f"{host}/pr/{product_id}"


def list_link(slug, host=SITE):
    return f"{host}/c/{slug}"


def image_link(product_code, index, size="y"):
    """The link of a product picture: the site files them under the brand
    code and the product code in lower case, by picture number. Sizes the
    product page uses: y (the largest), v, l, g, m, r, s (the smallest)."""
    code = product_code_plain(product_code)
    if not code or index is None:
        return None
    return f"{IMAGES}/{code[:3].lower()}/{code.lower()}/{size}/{index}.jpg"


def product_code_plain(code):
    """'NOW-01652' / 'now01652' -> 'NOW01652'; None when it is not a product code."""
    match = PRODUCT_CODE_RE.match(str(code or "").strip())
    return (match.group(1) + match.group(2)).upper() if match else None


def product_code_dashed(code):
    """'NOW01652' -> 'NOW-01652', as the site prints it; None when it is not a product code."""
    match = PRODUCT_CODE_RE.match(str(code or "").strip())
    return f"{match.group(1).upper()}-{match.group(2)}" if match else None


# ---- resolvers ---------------------------------------------------------------------------

def resolve_product(value):
    """A product id, a product code or a product / reviews link ->
    ("id", 323) or ("code", "NOW-01652")."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        match = _PRODUCT_PATH_RE.match(path)
        if not match:
            raise ValueError("That iherb.com link is not a product link. " + _PRODUCT_HELP)
        return ("id", int(match.group(1)))
    if PRODUCT_ID_RE.match(value) and int(value) > 0:
        return ("id", int(value))
    code = product_code_dashed(value)
    if code:
        return ("code", code)
    raise ValueError(_PRODUCT_HELP)


def resolve_products(value):
    """'323, NOW-01652, <link>' -> the product references in order, repeats
    dropped, at most MAX_BULK_PRODUCTS."""
    parts = [p.strip() for p in (value or "").split(",") if p.strip()]
    if not parts:
        raise ValueError("Give at least one product. " + _PRODUCT_HELP)
    refs_ = list(dict.fromkeys(resolve_product(p) for p in parts))
    if len(refs_) > MAX_BULK_PRODUCTS:
        raise ValueError(f"At most {MAX_BULK_PRODUCTS} products in one call (got {len(refs_)}).")
    return refs_


def _list_slug(value, help_text):
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        match = _LIST_PATH_RE.match(path) or _BRAND_PATH_RE.match(path)
        if not match or not SLUG_RE.match(match.group(1).lower()):
            raise ValueError("That iherb.com link is not a list page. " + help_text)
        return match.group(1).lower()
    slug = value.lower()
    if not SLUG_RE.match(slug):
        raise ValueError(help_text)
    return slug


def resolve_category(value):
    """A category slug or a /c/<slug> link -> the slug."""
    return _list_slug(value, _CATEGORY_HELP)


def resolve_category_filter(value):
    """The search filter: a category id (1855) stays a number in text; a
    slug or a link -> ("slug", <slug>), which the endpoint looks up."""
    value = (value or "").strip()
    if CATEGORY_ID_RE.match(value):
        return ("id", value)
    return ("slug", _list_slug(value, "Must be a category id (1855), a category slug (omega-3-fish-oil) or an "
                                      "iherb.com category link."))


def resolve_brand(value):
    """A brand slug or a brand link -> the slug."""
    return _list_slug(value, _BRAND_HELP)


def resolve_brand_or_code(value):
    """brands/details: a 3-letter brand code in upper case (NOW) ->
    ("code", "NOW"); a brand slug or link -> ("slug", "now-foods")."""
    value = (value or "").strip()
    if BRAND_CODE_RE.match(value):
        return ("code", value)
    return ("slug", _list_slug(value, "Must be a 3-letter brand code in upper case (NOW), a brand slug "
                                      "(now-foods) or an iherb.com brand link."))


def resolve_question(value):
    value = (value or "").strip().lower()
    if not QUESTION_ID_RE.match(value):
        raise ValueError(_QUESTION_HELP)
    return value
