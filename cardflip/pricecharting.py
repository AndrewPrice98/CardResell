"""PriceCharting (TCG) and SportsCardsPro (sports) price data.

Both sites run the same software, so one client handles both. Data comes
from scraping their public pages, from their paid API when you add a token,
or both (API prices are preferred, pages add price history and volume).
"""
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .http import Blocked

PRICECHARTING = "https://www.pricecharting.com"
SPORTSCARDSPRO = "https://www.sportscardspro.com"

# Menu categories -> (site, category slug on that site)
CATEGORIES = {
    "pokemon":  {"label": "Pokemon",              "group": "TCG",      "site": PRICECHARTING,  "slug": "pokemon-cards"},
    "magic":    {"label": "Magic: The Gathering", "group": "TCG",      "site": PRICECHARTING,  "slug": "magic-cards"},
    "yugioh":   {"label": "Yu-Gi-Oh!",            "group": "TCG",      "site": PRICECHARTING,  "slug": "yugioh-cards"},
    "onepiece": {"label": "One Piece",            "group": "TCG",      "site": PRICECHARTING,  "slug": "one-piece-cards"},
    "lorcana":  {"label": "Lorcana",              "group": "TCG",      "site": PRICECHARTING,  "slug": "lorcana-cards"},
    "nfl":      {"label": "NFL / Football",       "group": "Sports",   "site": SPORTSCARDSPRO, "slug": "football-cards"},
    "baseball": {"label": "Baseball",             "group": "Sports",   "site": SPORTSCARDSPRO, "slug": "baseball-cards"},
}

# Sealed product isn't graded, so skip it.
SEALED_WORDS = re.compile(
    r"\b(booster|box|pack|bundle|tin|collection|deck|case|display|blaster|hobby|"
    r"hanger|mega box|cello|starter|binder|sleeves?|playmat|etb)\b", re.I)

# API field -> our grade key. API prices are in pennies.
API_FIELDS = {
    "loose-price": "raw",
    "cib-price": "grade_7",
    "new-price": "grade_8",
    "graded-price": "grade_9",
    "box-only-price": "grade_9_5",
    "manual-only-price": "psa_10",
    "bgs-10-price": "bgs_10",
    "condition-17-price": "cgc_10",
    "condition-18-price": "sgc_10",
}

# "Full price guide" labels on a card page -> our grade key
FULL_GUIDE_LABELS = {
    "ungraded": "raw", "grade 7": "grade_7", "grade 8": "grade_8",
    "grade 9": "grade_9", "grade 9.5": "grade_9_5", "psa 10": "psa_10",
    "bgs 10": "bgs_10", "cgc 10": "cgc_10", "sgc 10": "sgc_10",
}

# Keys in the chart_data script on a card page
CHART_KEYS = {"used": "raw", "graded": "grade_9", "manualonly": "psa_10", "boxonly": "grade_9_5"}


def money(text):
    """'$1,005.00' -> 1005.0 ; '' -> None"""
    if not text:
        return None
    m = re.search(r"-?[\d,]+(?:\.\d+)?", text.replace("\xa0", " "))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def volume_per_month(text):
    """'3 sales per week' -> 13.0 sales a month."""
    m = re.search(r"([\d.,]+)\s+sales?\s+per\s+(day|week|month|year)", text or "", re.I)
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return round(n * {"day": 30, "week": 4.33, "month": 1, "year": 1 / 12}[m.group(2).lower()], 1)


def is_sealed(title):
    return bool(SEALED_WORDS.search(title or "")) and "#" not in (title or "")


class PriceChartingClient:
    def __init__(self, fetcher, settings, log=print):
        self.f = fetcher
        self.s = settings
        self.log = log

    # ---------- helpers ----------
    def _token_for(self, site):
        key = "pricecharting_api_token" if site == PRICECHARTING else "sportscardspro_api_token"
        if self.s.get("use_pricecharting_api") and self.s.get(key):
            return self.s[key]
        return None

    @staticmethod
    def site_for_url(url):
        return SPORTSCARDSPRO if "sportscardspro" in url else PRICECHARTING

    def _soup(self, url, method="GET", data=None):
        return BeautifulSoup(self.f.get_text(url, method=method, data=data), "lxml")

    # ---------- discovery ----------
    def popular_sets(self, category_key):
        """Sets listed under 'Most Popular ... Sets' on the category page,
        followed by the rest of the set list."""
        cat = CATEGORIES[category_key]
        soup = self._soup(f"{cat['site']}/category/{cat['slug']}")
        popular, others = [], []
        for box in soup.select("div.home-box"):
            links = box.select('a[href*="/console/"]')
            if not links:
                continue
            target = others if "all" in (box.get("class") or []) else popular
            for a in links:
                href = urljoin(cat["site"], a["href"])
                if not any(href == s["url"] for s in popular + others):
                    target.append({"name": a.get_text(strip=True), "url": href,
                                   "popular": target is popular})
        return popular + others

    def set_cards(self, set_url, pages=1, sort="popularity"):
        """All cards in a set with raw / grade 9 / PSA 10 prices."""
        cards = []
        cursor = 0
        for page in range(pages):
            if page == 0:
                soup = self._soup(f"{set_url}?sort={sort}")
            else:
                soup = self._soup(set_url, method="POST",
                                  data={"sort": sort, "when": "none", "cursor": str(cursor)})
            rows = self._parse_table(soup, set_url)
            if not rows:
                break
            cards.extend(rows)
            nxt = soup.select_one("form.next_page input[name=cursor]")
            if not nxt:
                break
            cursor = nxt.get("value", "")
        h1 = soup.find("h1") if cards else None
        set_name = clean_set_name(h1.get_text(" ", strip=True)) if h1 else ""
        for c in cards:
            c.setdefault("set", set_name)
        return cards

    def search(self, query, site=PRICECHARTING, limit=40):
        soup = self._soup(f"{site}/search-products?q={requests_quote(query)}&type=prices")
        rows = self._parse_table(soup, site)
        if not rows:
            # A search with one exact match redirects straight to the card page.
            single = self._parse_product_soup(soup, None)
            single["title"], single["set"] = title_and_set(soup)
            if single and single.get("title"):
                return [single]
        return rows[:limit]

    def _parse_table(self, soup, base_url):
        table = soup.find("table", id="games_table")
        if not table:
            return []
        headers = [th.get_text(" ", strip=True).lower() for th in table.select("thead th")]

        def col(*names):
            for i, h in enumerate(headers):
                if h in names:
                    return i
            return None

        idx = {"raw": col("ungraded", "loose"), "grade_9": col("grade 9"),
               "psa_10": col("psa 10"), "set": col("set")}
        out = []
        for tr in table.select("tbody tr"):
            tds = tr.find_all("td", recursive=False)
            title_td = tr.find("td", class_="title")
            if not title_td or not title_td.find("a"):
                continue
            a = title_td.find("a")
            title = a.get_text(" ", strip=True)
            if is_sealed(title):
                continue
            img = tr.select_one("td.image img")
            card = {
                "id": tr.get("data-product") or "",
                "title": title,
                "url": urljoin(base_url, a["href"]),
                "image": img.get("src") if img else "",
                "site": self.site_for_url(base_url),
                "prices": {},
            }
            for key, i in idx.items():
                if i is None or i >= len(tds):
                    continue
                if key == "set":
                    card["set"] = tds[i].get_text(" ", strip=True)
                else:
                    v = money(tds[i].get_text(" ", strip=True))
                    if v is not None:
                        card["prices"][key] = v
            out.append(card)
        return out

    # ---------- comps ----------
    def sales(self, url, fresh=False):
        """Recent sold comps on the card page, grouped by grade label.

        Returns (card, {"PSA 10": [{"date","title","price","url","source"}...], ...})
        """
        html = self.f.get_text(url, use_cache=not fresh)
        soup = BeautifulSoup(html, "lxml")
        card = self._parse_product_soup(soup, {"id": "", "title": "", "url": url, "image": "",
                                                "site": self.site_for_url(url), "prices": {}})
        card["title"], card["set"] = title_and_set(soup)
        img = soup.select_one("#product_details img, .cover img, img.js-show-dialog")
        if img and img.get("src"):
            card["image"] = img["src"]

        labels = {}
        for opt in soup.select('option[value^="completed-auctions"]'):
            labels[opt["value"]] = re.sub(r"\s*\(\d+\)\s*$", "", opt.get_text(" ", strip=True))
        grouped = {}
        for div in soup.select('div[class^="completed-auctions"]'):
            classes = div.get("class") or []
            if "tab" in classes:
                continue
            key = classes[0]
            label = labels.get(key, key.replace("completed-auctions-", "").replace("-", " ").title())
            rows = []
            for tr in div.select("tr[id]"):
                date_td = tr.find("td", class_="date")
                title_td = tr.find("td", class_="title")
                price_el = tr.select_one("td.numeric .js-price") or tr.find("td", class_="numeric")
                if not (date_td and title_td and price_el):
                    continue
                price = money(price_el.get_text(" ", strip=True))
                if price is None:
                    continue
                a = title_td.find("a")
                src = re.search(r"\[([^\]]+)\]\s*$", title_td.get_text(" ", strip=True))
                rows.append({
                    "date": date_td.get_text(strip=True),
                    "title": a.get_text(" ", strip=True) if a else title_td.get_text(" ", strip=True),
                    "price": price,
                    "url": a["href"] if a and a.get("href") else "",
                    "source": src.group(1) if src else "",
                })
            if rows:
                grouped[label] = rows
        return card, grouped

    # ---------- card details ----------
    def card_details(self, card):
        """Adds every grade price, 24-month history and sales volume to card."""
        token = self._token_for(card.get("site", PRICECHARTING))
        if token and card.get("id"):
            try:
                self._api_details(card, token)
            except Blocked:
                raise
            except Exception as e:  # keep going with scraping
                self.log(f"API lookup failed for {card['title']}: {e}")
        if self.s.get("use_scraping"):
            soup = self._soup(card["url"])
            self._parse_product_soup(soup, card)
        return card

    def _api_details(self, card, token):
        data = self.f.get_json(f"{card['site']}/api/product", params={"t": token, "id": card["id"]})
        if data.get("status") == "error":
            raise RuntimeError(data.get("error-message", "API error"))
        for field, key in API_FIELDS.items():
            v = data.get(field)
            if isinstance(v, (int, float)) and v > 0:
                card["prices"][key] = v / 100.0
        if data.get("sales-volume"):
            try:
                card.setdefault("volume", {})["total_per_year"] = float(data["sales-volume"])
            except (TypeError, ValueError):
                pass
        card["source_prices"] = "PriceCharting API"

    def _parse_product_soup(self, soup, card):
        if card is None:
            title_el = soup.select_one("h1#product_name") or soup.find("h1")
            canon = soup.find("link", rel="canonical")
            url = canon["href"] if canon and canon.get("href") else ""
            card = {"id": "", "title": title_el.get_text(" ", strip=True) if title_el else "",
                    "url": url, "image": "", "site": self.site_for_url(url or PRICECHARTING),
                    "prices": {}}
            img = soup.select_one("#product_details img, .cover img")
            if img:
                card["image"] = img.get("src", "")
        prices = card.setdefault("prices", {})
        from_api = card.get("source_prices") == "PriceCharting API"

        # Full price guide: every grade incl. BGS/CGC/SGC 10
        guide = soup.find(id="full-prices")
        if guide:
            for tr in guide.find_all("tr"):
                tds = tr.find_all("td")
                if len(tds) >= 2:
                    label = tds[0].get_text(" ", strip=True).lower()
                    key = FULL_GUIDE_LABELS.get(label)
                    v = money(tds[1].get_text(" ", strip=True))
                    if key and v is not None and (not from_api or key not in prices):
                        prices[key] = v
        # Main price box (fallback if the guide is missing)
        for el_id, key in (("used_price", "raw"), ("graded_price", "grade_9"),
                           ("manual_only_price", "psa_10"), ("box_only_price", "grade_9_5")):
            td = soup.find(id=el_id)
            if td and key not in prices:
                v = money((td.select_one(".price") or td).get_text(" ", strip=True))
                if v is not None:
                    prices[key] = v

        # Sales volume row: columns line up with the main price box
        vol = card.setdefault("volume", {})
        for td in soup.select("tr.sales_volume td[data-show-tab]"):
            tab = td.get("data-show-tab", "")
            per_month = volume_per_month(td.get_text(" ", strip=True))
            if per_month is None:
                continue
            if tab.endswith("-used"):
                vol["raw_per_month"] = per_month
            elif tab.endswith("-manual-only"):
                vol["psa_10_per_month"] = per_month
            elif tab.endswith("-graded"):
                vol["grade_9_per_month"] = per_month

        # Price history
        m = re.search(r"chart_data\s*=\s*(\{.*?\})\s*;", str(soup), re.S)
        if m:
            try:
                chart = json.loads(m.group(1))
                hist = {}
                for src, key in CHART_KEYS.items():
                    pts = [(t, p / 100.0) for t, p in chart.get(src, []) if p]
                    if pts:
                        hist[key] = pts
                card["history"] = hist
            except ValueError:
                pass
        if not card.get("source_prices"):
            card["source_prices"] = "PriceCharting page"
        return card


def title_and_set(soup):
    """Card page h1 holds 'Card name' followed by a link to its set."""
    h1 = soup.select_one("h1#product_name") or soup.find("h1")
    if not h1:
        return "", ""
    h1 = BeautifulSoup(str(h1), "lxml").find("h1")  # copy, so the page isn't changed
    link = h1.find("a")
    set_name = link.get_text(" ", strip=True) if link else ""
    if link:
        link.extract()
    return h1.get_text(" ", strip=True), set_name


def clean_set_name(text):
    """'Prices for Pokemon Prismatic Evolutions Pokemon Cards' -> 'Pokemon Prismatic Evolutions'"""
    name = re.sub(r"^\s*Prices for\s+", "", text, flags=re.I).strip()
    words = name.split()
    if words and words[-1].lower() == "cards":
        words = words[:-1]
        for k in (3, 2, 1):  # drop a repeated category word(s) at the end
            if len(words) > k and [w.lower() for w in words[-k:]] == [w.lower() for w in words[:k]]:
                words = words[:-k]
                break
        else:
            if len(words) > 1:
                words = words[:-1]
    return " ".join(words)


def requests_quote(s):
    from urllib.parse import quote_plus
    return quote_plus(s)
