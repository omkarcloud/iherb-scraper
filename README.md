# 🚀 iHerb Scraper

iHerb Scraper is a **free and open-source** scraper that gets you **unlimited** detailed iHerb data for free.

## ✨ What Can I Get?

- 🛒 **Full details of 43,000+ products** — price, discounts, stock, UPC, supplement facts, ingredients, variants and best-seller ranks
- ⭐ **60M+ customer reviews & Q&A** — rating, text, photos, country and language, an AI summary of the reviews, questions and their answers
- 🏷️ **1,900+ brands & 363 categories** — brand profiles with their websites, and every product of a brand or category, sorted and filtered your way
- 🌍 **Local prices in 180+ countries** — 81 currencies, 46 languages, and the stock and products each country's store ships

## 🛒 Example: A Full iHerb Product

```json
{
  "id": 323,
  "name": "NOW Foods, Omega-3 Fish Oil, Molecularly Distilled, 1,000 mg, 200 Softgels",
  "link": "https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323",
  "product_code": "NOW-01652",
  "upc": "733739016522",
  "brand": { "code": "NOW", "name": "NOW Foods", "link": "https://www.iherb.com/c/now-foods" },
  "website": "http://www.nowfoods.com/",
  "suggested_use": "Take 2 softgels twice daily with food.",
  "supplement_facts": {
    "serving_size": "2 Softgels",
    "servings_per_container": "100",
    "nutrients": [{ "name": "Eicosapentaenoic Acid (EPA)", "amount": "360 mg", "daily_value": "†" }, { "name": "Docosahexaenoic Acid (DHA)", "amount": "240 mg", "daily_value": "†" }]
  },
  "size": "200 Softgels",
  "first_available": "2007-06",
  "image": "https://cloudinary.images-iherb.com/image/upload/f_auto,q_auto:eco/images/now/now01652/y/88.jpg",
  "price": { "amount": 13.22, "currency": "USD", "per_unit": "$0.13/serving", "subscription_amount": 12.56 },
  "availability": { "is_in_stock": true, "stock_quantity": 8339, "expiry_date": "2029-04-01" },
  "rating": 4.8,
  "reviews_count": 86191,
  "recent_sales": "10,000+ sold in 30 days",
  "rankings": [{ "rank": 7, "category": { "name": "Omega-3 Fish Oil", "link": "https://www.iherb.com/c/omega-3-fish-oil" } }],
  "variants": [{ "name": "Potency", "options": [{ "label": "1000 mg", "product_id": 18104, "price": 24.5 }] }]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free iHerb Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/iherb-scraper
cd iherb-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No browser needed: the scraper reads iHerb's own pages and JSON calls over plain HTTP. Your own connection is fine to start.

Running more than a few hundred calls? iHerb sits behind Cloudflare and PerimeterX and can challenge your IP. Set `IHERB_PROXY=http://user:pass@host:port` to a datacenter proxy and keep going.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/products/details?product=323"
```

```json
{
  "id": 323,
  "name": "NOW Foods, Omega-3 Fish Oil, Molecularly Distilled, 1,000 mg, 200 Softgels",
  "link": "https://www.iherb.com/pr/now-foods-omega-3-fish-oil-molecularly-distilled-1-000-mg-200-softgels/323",
  "product_code": "NOW-01652",
  "upc": "733739016522",
  "brand": { "code": "NOW", "name": "NOW Foods", "link": "https://www.iherb.com/c/now-foods" },
  "website": "http://www.nowfoods.com/",
  "size": "200 Softgels",
  "potency": "1,000 mg",
  "price": { "amount": 13.22, "currency": "USD", "per_unit": "$0.13/serving" },
  "availability": { "is_in_stock": true, "stock_quantity": 8339, "expiry_date": "2029-04-01" },
  "rating": 4.8,
  "reviews_count": 86191,
  "recent_sales": "10,000+ sold in 30 days",
  "rankings": [{ "rank": 8, "category": { "name": "Omega-3 Fish Oil", "link": "https://www.iherb.com/c/omega-3-fish-oil" } }],
  "first_available": "2007-06",
  "store": { "country": "US", "currency": "USD", "language": "en-US" }
}
```

All 16 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

16 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Product Details | `/products/details` | One product in full: price, stock, supplement facts, UPC, ranks (website contacts: hosted API only) |
| Search Suggestions | `/products/suggestions` | Keywords and products for the first letters of a search |
| Search Products | `/products/search` | Products by keyword or UPC, with 11 sorts and 14 filters |
| Product Deals | `/products/deals` | Deals, new products and trial offers with their discounts |
| Product Reviews / Review Summary | `/products/reviews`, `/products/reviews/summary` | Every review, plus star counts, an AI summary and top reviews |
| Product Questions / Question Answers | `/products/questions`, `/products/questions/answers` | Shoppers' questions and every answer, best answer first |
| Related Products | `/products/related` | The products iHerb shows next to any product |
| Bulk Products | `/products/bulk` | Up to 50 full product records in one call (website contacts: hosted API only) |
| Brand Details | `/brands/details` | A brand's profile, website and categories (website contacts: hosted API only) |
| Brand Products / Category Products | `/brands/products`, `/categories/products` | Every product of a brand or category, with the same filters |
| Brands / Categories | `/brands/list`, `/categories/list` | Every brand from A to Z and the full category tree |
| Product Filters | `/products/filters` | Every filter of a search or category, with its counts |

Prices, stock and texts follow the store you pick: `country`, `currency` and `language` work on every catalog endpoint.

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/iherb-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=iherb-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/iherb-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=iherb-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://iherb-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/products/details",
    params={"product": "323"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about iHerb Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/iherb-scraper-github-whatsapp)

[![Ask Us by Email about iHerb Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20iHerb%20Scraper%20API&body=I%20need%20help%20using%20the%20iHerb%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/iherb-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/iherb-scraper)
