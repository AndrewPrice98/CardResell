"""Comps lookup: type a card name, get recent sold prices for every grade."""
import re
import statistics
from datetime import date, datetime, timedelta

from . import config
from .analyzer import analyze
from urllib.parse import quote_plus

from .ebay import EbayClient, search_terms
from .http import Blocked, Fetcher
from .pricecharting import PRICECHARTING, SPORTSCARDSPRO, PriceChartingClient

GRADE_ORDER = ["Ungraded", "PSA 10", "Grade 9.5", "Grade 9", "Grade 8", "Grade 7",
               "BGS 10", "BGS 10 Black", "CGC 10", "CGC 10 Prist.", "SGC 10", "TAG 10", "ACE 10",
               "Grade 6", "Grade 5", "Grade 4", "Grade 3", "Grade 2", "Grade 1"]


def _clients():
    s = config.load()
    f = Fetcher(delay=float(s["request_delay_seconds"]), cache_hours=float(s["cache_hours"]))
    return s, PriceChartingClient(f, s), EbayClient(f, s)


def clean_ebay_url(url):
    m = re.search(r"ebay\.com/itm/(\d+)", url or "")
    return f"https://www.ebay.com/itm/{m.group(1)}" if m else url


def search(query, where="both"):
    s, pc, _ = _clients()
    sites = {"tcg": [PRICECHARTING], "sports": [SPORTSCARDSPRO]}.get(where, [PRICECHARTING, SPORTSCARDSPRO])
    matches, notes = [], []
    for site in sites:
        try:
            for c in pc.search(query, site=site, limit=30):
                c["group"] = "Sports" if site == SPORTSCARDSPRO else "TCG"
                matches.append(c)
        except Blocked as e:
            notes.append(str(e))
        except Exception as e:
            notes.append(f"Search failed on {site.split('//')[1]}: {e}")
    return {"matches": matches, "notes": notes}


def _stats(rows):
    prices = [r["price"] for r in rows]
    today = date.today()
    recent = []
    for r in rows:
        try:
            if datetime.strptime(r["date"], "%Y-%m-%d").date() >= today - timedelta(days=30):
                recent.append(r["price"])
        except ValueError:
            pass
    return {
        "count": len(prices),
        "sold_30d": len(recent),
        "median": round(statistics.median(prices), 2),
        "average": round(statistics.mean(prices), 2),
        "low": min(prices), "high": max(prices),
        "last_price": rows[0]["price"], "last_date": rows[0]["date"],
        "median_30d": round(statistics.median(recent), 2) if recent else None,
        # What it's worth now: 30-day median if there are 3+ recent sales, else last 5 sales
        "current": round(statistics.median(recent), 2) if len(recent) >= 3
                   else round(statistics.median(prices[:5]), 2),
    }


def lookup(url, fresh=False):
    s, pc, eb = _clients()
    card, grouped = pc.sales(url, fresh=fresh)
    card["group"] = "Sports" if "sportscardspro" in url else "TCG"
    grades = []
    for label in sorted(grouped, key=lambda g: GRADE_ORDER.index(g) if g in GRADE_ORDER else 99):
        rows = sorted(grouped[label], key=lambda r: r["date"], reverse=True)
        for r in rows:
            r["url"] = clean_ebay_url(r["url"])
        grades.append({"grade": label, "stats": _stats(rows), "sales": rows})

    notes = []
    ebay_live = {}
    if eb.api_enabled:
        try:
            ebay_live["raw"] = eb.raw_listings(card, card["group"])
        except Exception as e:
            notes.append(f"eBay listings lookup failed: {e}")
    ebay_sold = None
    if s.get("use_ebay_sold_scrape"):
        try:
            ebay_sold = eb.sold_raw(card, card["group"])
        except Exception as e:
            notes.append(f"eBay sold lookup failed: {e}")
        if eb.sold_blocked:
            notes.append("eBay blocked the sold-listings page, so only PriceCharting comps are shown.")

    # Use real comp medians for the grading maths where available
    by = {g["grade"]: g["stats"] for g in grades}
    key_for = {"Ungraded": "raw", "PSA 10": "psa_10", "Grade 9": "grade_9", "Grade 9.5": "grade_9_5",
               "CGC 10": "cgc_10", "SGC 10": "sgc_10", "BGS 10": "bgs_10"}
    for label, key in key_for.items():
        st = by.get(label)
        if st and st["count"] >= 3:
            card["prices"][key] = st["current"]
    if ebay_live.get("raw"):
        card["ebay"] = ebay_live["raw"]
    analyze(card, s, ["PSA", "BGS", "CGC", "SGC"])

    hist = card.get("history") or {}
    return {
        "card": {k: card.get(k) for k in ("title", "set", "url", "image", "prices", "volume", "trend",
                                          "grading", "best_company", "best", "buy_price", "buy_source",
                                          "thin_sales")},
        "history": {k: v[-24:] for k, v in hist.items() if k in ("raw", "psa_10")},
        "grades": grades,
        "ebay_live": ebay_live,
        "ebay_sold": ebay_sold,
        "ebay_sold_search": f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(search_terms(card))}&LH_Sold=1&LH_Complete=1",
        "notes": notes,
    }
