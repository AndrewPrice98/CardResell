"""eBay data.

* Official Browse API (free key from developer.ebay.com): current raw
  listings, so you can see the cheapest raw copy you could buy right now.
* Sold listings page (scraped, best effort): recent raw sales count and
  average sold price. eBay often blocks automated visits; when it does,
  the scan carries on without this data.
"""
import base64
import re
import statistics
import time
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from .http import Blocked

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
SOLD_URL = "https://www.ebay.com/sch/i.html"

# eBay categories: CCG individual cards, sports trading card singles
EBAY_CATEGORY = {"TCG": "183454", "Sports": "261328"}
UNGRADED_CONDITION = "4000"

GRADED_WORDS = re.compile(r"\b(psa|bgs|beckett|cgc|sgc|tag|ace|graded|slab|gem mint \d)\b", re.I)
JUNK_WORDS = re.compile(r"\b(lot|proxy|custom|reprint|orica|fan art|digital|choose|pick|you pick|set of)\b", re.I)


def card_number(title):
    m = re.search(r"#\s*([A-Za-z0-9\-/]+)", title or "")
    return m.group(1).lower() if m else None


def search_terms(card):
    """'Umbreon ex #161' + 'Pokemon Prismatic Evolutions' -> 'Umbreon ex 161 Prismatic Evolutions'"""
    title = re.sub(r"\[.*?\]", "", card["title"]).replace("#", " ")
    set_name = card.get("set", "")
    set_name = re.sub(r"^(Pokemon|Magic|YuGiOh|Yugioh|One Piece|Lorcana)\s+", "", set_name, flags=re.I)
    set_name = re.sub(r"\b(Football|Baseball) Cards\b", "", set_name, flags=re.I)
    q = f"{title} {set_name}"
    return re.sub(r"\s+", " ", q).strip()


def listing_matches(listing_title, card):
    t = listing_title or ""
    if GRADED_WORDS.search(t) or JUNK_WORDS.search(t):
        return False
    num = card_number(card["title"])
    if num and not re.search(rf"(?<![\w]){re.escape(num.split('/')[0])}(?![\w])", t.lower()):
        return False
    first_word = re.sub(r"[^\w]", "", card["title"].split()[0]).lower() if card["title"].split() else ""
    return not first_word or first_word in t.lower()


class EbayClient:
    def __init__(self, fetcher, settings, log=print):
        self.f = fetcher
        self.s = settings
        self.log = log
        self._token = None
        self._token_expiry = 0
        self.sold_blocked = False

    # ---------- official API ----------
    @property
    def api_enabled(self):
        return bool(self.s.get("use_ebay_api") and self.s.get("ebay_client_id") and self.s.get("ebay_client_secret"))

    def _get_token(self):
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        creds = f"{self.s['ebay_client_id']}:{self.s['ebay_client_secret']}"
        resp = self.f.session.post(
            TOKEN_URL,
            headers={"Authorization": "Basic " + base64.b64encode(creds.encode()).decode(),
                     "Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
            timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"eBay sign-in failed (HTTP {resp.status_code}). Check your eBay keys in Settings.")
        data = resp.json()
        self._token = data["access_token"]
        self._token_expiry = time.time() + int(data.get("expires_in", 7200))
        return self._token

    def raw_listings(self, card, group):
        """Cheapest matching raw Buy It Now listings right now."""
        params = {
            "q": search_terms(card),
            "category_ids": EBAY_CATEGORY.get(group, "183454"),
            "filter": f"conditionIds:{{{UNGRADED_CONDITION}}},buyingOptions:{{FIXED_PRICE}}",
            "limit": "50",
        }
        headers = {"Authorization": f"Bearer {self._get_token()}",
                   "X-EBAY-C-MARKETPLACE-ID": self.s.get("ebay_marketplace", "EBAY_US")}
        data = self.f.get_json(SEARCH_URL, params=params, headers=headers, use_cache=False)
        items = []
        for it in data.get("itemSummaries", []) or []:
            if not listing_matches(it.get("title", ""), card):
                continue
            try:
                price = float(it["price"]["value"])
            except (KeyError, TypeError, ValueError):
                continue
            ship = 0.0
            opts = it.get("shippingOptions") or []
            if opts and opts[0].get("shippingCost"):
                try:
                    ship = float(opts[0]["shippingCost"]["value"])
                except (TypeError, ValueError):
                    pass
            items.append({"title": it.get("title"), "price": round(price + ship, 2),
                          "url": it.get("itemWebUrl"),
                          "image": (it.get("image") or {}).get("imageUrl", "")})
        items.sort(key=lambda x: x["price"])
        if not items:
            return {"count": 0}
        return {
            "count": len(items),
            "lowest": items[0]["price"],
            "median": round(statistics.median(i["price"] for i in items), 2),
            "lowest_url": items[0]["url"],
            "lowest_title": items[0]["title"],
        }

    # ---------- sold listings (scraped) ----------
    def sold_raw(self, card, group):
        """Raw copies sold in the last 30 days (from the eBay sold search page)."""
        if self.sold_blocked:
            return None
        params = {"_nkw": search_terms(card), "LH_Sold": "1", "LH_Complete": "1", "_ipg": "120",
                  "_sacat": EBAY_CATEGORY.get(group, "0")}
        try:
            html = self.f.get_text(SOLD_URL, params=params)
        except Blocked as e:
            self.sold_blocked = True
            self.log(f"eBay sold listings unavailable: {e} Continuing without them.")
            return None
        soup = BeautifulSoup(html, "lxml")
        cutoff = datetime.now() - timedelta(days=30)
        prices = []
        for li in soup.select("li.s-item, li.s-card, div.s-item, div.s-card"):
            title_el = li.select_one(".s-item__title, .s-card__title")
            price_el = li.select_one(".s-item__price, .s-card__price")
            if not title_el or not price_el:
                continue
            title = title_el.get_text(" ", strip=True)
            if title.lower().startswith("shop on ebay") or not listing_matches(title, card):
                continue
            text = li.get_text(" ", strip=True)
            m = re.search(r"Sold\s+([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4})", text)
            if m:
                try:
                    if datetime.strptime(m.group(1), "%b %d, %Y") < cutoff:
                        continue
                except ValueError:
                    pass
            p = re.search(r"\$([\d,]+\.\d{2})", price_el.get_text(" ", strip=True))
            if p:
                prices.append(float(p.group(1).replace(",", "")))
        url = f"{SOLD_URL}?_nkw={quote_plus(params['_nkw'])}&LH_Sold=1&LH_Complete=1"
        if not prices:
            return {"sold_30d": 0, "url": url}
        return {"sold_30d": len(prices), "avg_price": round(statistics.mean(prices), 2),
                "median_price": round(statistics.median(prices), 2), "url": url}
