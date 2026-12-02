"""Settings: API keys, grading fees, selling fees and scan options.

Saved to settings.json next to app.py. Everything can be edited from the
Settings panel in the web page.
"""
import copy
import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")
CACHE_PATH = os.path.join(BASE_DIR, "cache.sqlite3")

# Fees are approximate starting points. Grading companies change prices
# often: check their websites and update these in Settings.
DEFAULTS = {
    "pricecharting_api_token": "",     # pricecharting.com paid API (TCG)
    "sportscardspro_api_token": "",    # sportscardspro.com paid API (sports)
    "ebay_client_id": "",              # developer.ebay.com App ID
    "ebay_client_secret": "",          # developer.ebay.com Cert ID
    "ebay_marketplace": "EBAY_US",

    "use_pricecharting_api": True,     # used only when a token is set
    "use_scraping": True,              # PriceCharting/SportsCardsPro pages
    "use_ebay_api": True,              # used only when keys are set
    "use_ebay_sold_scrape": True,      # eBay sold listings page (best effort)

    "request_delay_seconds": 1.5,      # pause between web requests
    "cache_hours": 12,                 # reuse downloaded pages this long
    "sets_to_scan": 5,                 # popular sets picked by default
    "pages_per_set": 1,                # 150 cards per page, most popular first
    "cards_to_deep_check": 25,         # cards to fetch full details for

    "chance_of_top_grade": 0.40,       # your estimate that a raw card gets a 10
    "shipping_per_card": 5.00,         # shipping + insurance to the grader and back
    "selling_fee_percent": 13.25,      # eBay final value fee etc.
    "grading_companies": {
        "PSA": {"enabled": True, "tiers": [[499, 25.0], [999, 75.0], [1499, 100.0], [2499, 150.0], [4999, 300.0], [9999, 500.0]]},
        "BGS": {"enabled": True, "tiers": [[499, 25.0], [999, 50.0], [2499, 100.0], [4999, 250.0], [9999, 400.0]]},
        "CGC": {"enabled": True, "tiers": [[499, 18.0], [999, 40.0], [2499, 75.0], [4999, 150.0], [9999, 300.0]]},
        "SGC": {"enabled": True, "tiers": [[499, 15.0], [999, 40.0], [2499, 75.0], [4999, 150.0], [9999, 300.0]]},
    },
}

_lock = threading.Lock()


def _merge(base, override):
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    with _lock:
        data = {}
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        return _merge(DEFAULTS, data)


def save(new_settings):
    merged = _merge(load(), new_settings)
    with _lock:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2)
    return merged


SECRET_KEYS = ("pricecharting_api_token", "sportscardspro_api_token", "ebay_client_secret")


def public_view(settings):
    """Settings safe to send to the browser: secrets are masked."""
    s = copy.deepcopy(settings)
    for k in SECRET_KEYS:
        s[k] = "********" if s.get(k) else ""
    return s
