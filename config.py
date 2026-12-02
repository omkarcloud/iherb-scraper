"""Configuration for the iHerb Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT          port the API listens on (default 8000)
    IHERB_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                  (default: none, requests go out from your own connection).
                  Running more than a few hundred calls? iHerb sits behind
                  Cloudflare and PerimeterX and can challenge your IP. Set
                  IHERB_PROXY to a datacenter proxy and keep going.
    CACHE         0 fetches anew on every call (default 1: an answer is kept in memory for
                  a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

IHERB_PROXY = os.environ.get("IHERB_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
IHERB_DEFAULT_COUNTRY = 'US'
IHERB_DEFAULT_CURRENCY = 'USD'
IHERB_DEFAULT_LANGUAGE = 'en-US'
IHERB_EXIT = IHERB_PROXY      # the exit every session leaves through: your proxy, or direct
IHERB_FALLBACK_EXITS = ()
IHERB_RETRY_BACKOFF = 0.3
IHERB_RETURN_EXPIRY_DATE = True
IHERB_RETURN_IN_CART_PRICE = True
IHERB_RETURN_STOCK_QUANTITY = True
IHERB_TRIES = 4 if IHERB_PROXY else 1   # tries of a refused call, each on a new proxy session; without a proxy a retry would leave from the same IP
IHERB_UGC_CALLS_PER_SESSION = 25
MAX_RETRIES = 3
RETRY_BACKOFF = 2
