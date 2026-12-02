"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from iherb import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # The full record of NOW Foods Omega-3 Fish Oil: price, discounts, stock, supplement facts,
    # ingredients, UPC, variants and best-seller ranks.
    save("products_details.json", run(schemas.ProductSchema, api.product_details, product='323'))

    # What the search box suggests for "vitam": 10 keywords and 10 products with price and rating.
    save("products_suggestions.json", run(schemas.SuggestionsSchema, api.products_suggestions, query='vitam'))

    # The first 48 products for "vitamin c": name, brand, price, discount, rating, reviews and stock.
    save("products_search.json", run(schemas.SearchSchema, api.products_search, query='vitamin c'))
