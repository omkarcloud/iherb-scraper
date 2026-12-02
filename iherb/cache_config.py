"""Cache TTL per /iherb/* surface (cache.py, keyed on the validated params).

Prices move with the site's daily deals and its promo codes (a code is
printed on the cards for a day or a week), stock moves through the day; the
catalog itself (names, codes, categories, brands) moves slowly.
"""
from datetime import timedelta

# search / category / brand / deals pages: prices, deal progress and the
# order of a "featured" list change through the day
LISTING_CACHE = timedelta(hours=1)
# the data call's product record (details, bulk): price, discounts, stock
PRODUCT_CACHE = timedelta(hours=1)
# what only the product page carries (UPC, category paths, first-sold month,
# shipping weight, "sold in 30 days"): fixed but for the last one, a rounded
# 30-day figure
PRODUCT_PAGE_CACHE = timedelta(hours=12)
# a product code -> its id, and "this product exists": never changes
PRODUCT_ID_CACHE = timedelta(days=30)
# a page of reviews: a popular product gains a few an hour, most a few a week
REVIEWS_CACHE = timedelta(hours=6)
# the star histogram, the per-language counts and the site's written summary
REVIEW_SUMMARY_CACHE = timedelta(hours=12)
# questions and answers: a handful a month on a popular product
QUESTIONS_CACHE = timedelta(hours=12)
# the search box's suggestions follow what people search this week
SUGGESTIONS_CACHE = timedelta(hours=12)
# filter values and their counts: follow the catalog and the stock
FILTERS_CACHE = timedelta(hours=6)
# the related strip is recomputed by the site about daily
RELATED_CACHE = timedelta(hours=12)
# the brand list, the category menu, a brand's record, a category's number
CATALOG_CACHE = timedelta(hours=24)
CATEGORY_ID_CACHE = timedelta(days=30)
