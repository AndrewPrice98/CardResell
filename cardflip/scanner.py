"""Runs a scan in a background thread and reports progress to the web page."""
import threading
import time
import traceback
import uuid

from . import config
from .analyzer import analyze, grading_fee
from .ebay import EbayClient
from .http import Blocked, Fetcher
from .recommend import recommend
from .pricecharting import CATEGORIES, PRICECHARTING, SPORTSCARDSPRO, PriceChartingClient

JOBS = {}


class Job:
    def __init__(self, request):
        self.id = uuid.uuid4().hex[:12]
        self.request = request
        self.status = "running"
        self.stage = "Starting"
        self.done = 0
        self.total = 0
        self.log_lines = []
        self.results = []
        self.recommendation = None
        self.error = None
        self.cancelled = False
        self.started = time.time()

    def log(self, msg):
        self.log_lines.append(f"{time.strftime('%H:%M:%S')}  {msg}")
        self.log_lines = self.log_lines[-200:]

    def to_dict(self, since=0):
        return {"id": self.id, "status": self.status, "stage": self.stage, "done": self.done,
                "total": self.total, "log": self.log_lines, "error": self.error,
                "results": self.results, "recommendation": self.recommendation}


def start(request):
    job = Job(request)
    JOBS[job.id] = job
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def _quick_profit(card, settings):
    """Rough PSA-only estimate from the set table, used to pick cards for the deep check."""
    p = card.get("prices", {})
    raw, top = p.get("raw"), p.get("psa_10")
    if not raw or not top:
        return None
    psa = settings["grading_companies"]["PSA"]
    fee, _ = grading_fee(psa["tiers"], top)
    keep = 1 - settings["selling_fee_percent"] / 100
    return top * keep - raw - fee - settings["shipping_per_card"]


def _run(job):
    req = job.request
    settings = config.load()
    try:
        fetcher = Fetcher(delay=float(settings["request_delay_seconds"]),
                          cache_hours=float(settings["cache_hours"]))
        pc = PriceChartingClient(fetcher, settings, log=job.log)
        eb = EbayClient(fetcher, settings, log=job.log)
        category = req.get("category")
        min_raw = float(req.get("min_raw") or 0)
        max_raw = float(req["max_raw"]) if req.get("max_raw") not in (None, "") else None
        companies = req.get("companies") or ["PSA", "BGS", "CGC", "SGC"]

        if not settings.get("use_scraping") and not (settings.get("pricecharting_api_token") or settings.get("sportscardspro_api_token")):
            raise RuntimeError("Scraping is turned off and no PriceCharting API token is set. "
                               "Turn one on in Settings.")

        # 1. Gather candidate cards
        candidates = []
        if category == "custom":
            query = (req.get("query") or "").strip()
            if not query:
                raise RuntimeError("Type something in the search box first.")
            sites = {"tcg": [PRICECHARTING], "sports": [SPORTSCARDSPRO]}.get(req.get("search_site"), [PRICECHARTING, SPORTSCARDSPRO])
            for site in sites:
                job.stage = f"Searching {site.split('//')[1]}"
                try:
                    found = pc.search(query, site=site)
                    for c in found:
                        c["group"] = "Sports" if site == SPORTSCARDSPRO else "TCG"
                    job.log(f"Found {len(found)} cards for '{query}' on {site.split('//')[1]}")
                    candidates.extend(found)
                except Blocked as e:
                    job.log(str(e))
        else:
            if category not in CATEGORIES:
                raise RuntimeError(f"Unknown category {category}")
            group = CATEGORIES[category]["group"]
            set_urls = req.get("sets") or []
            if not set_urls:
                sets = pc.popular_sets(category)
                set_urls = [s["url"] for s in sets[: int(settings["sets_to_scan"])]]
            for i, url in enumerate(set_urls, 1):
                if job.cancelled:
                    break
                job.stage = f"Reading set {i} of {len(set_urls)}"
                try:
                    cards = pc.set_cards(url, pages=int(settings["pages_per_set"]))
                except Blocked as e:
                    job.log(str(e))
                    break
                for c in cards:
                    c["group"] = group
                job.log(f"{cards[0]['set'] if cards else url}: {len(cards)} cards")
                candidates.extend(cards)

        if not candidates:
            raise RuntimeError("No cards found. The site may be blocking requests from this network, "
                               "or the search had no matches.")

        # 2. Price filter + pick the most promising for a deep check
        def in_range(c):
            raw = c["prices"].get("raw")
            if raw is None:
                return category == "custom"
            return raw >= min_raw and (max_raw is None or raw <= max_raw)

        pool = [c for c in candidates if in_range(c)]
        seen = set()
        unique = []
        for c in pool:
            if c["url"] not in seen:
                seen.add(c["url"])
                unique.append(c)
        if category == "custom":
            shortlist = unique[: int(settings["cards_to_deep_check"])]
        else:
            ranked = [(c, _quick_profit(c, settings)) for c in unique]
            ranked = [(c, q) for c, q in ranked if q is not None and q > 0]
            ranked.sort(key=lambda x: x[1], reverse=True)
            shortlist = [c for c, _ in ranked[: int(settings["cards_to_deep_check"])]]
        job.log(f"{len(unique)} cards in your price range; checking the top {len(shortlist)} in detail")
        if not shortlist:
            raise RuntimeError("No cards in your price range look profitable at PSA 10. "
                               "Try a wider price range or other sets.")

        # 3. Deep check
        job.total = len(shortlist)
        blocked_pages = False
        for card in shortlist:
            if job.cancelled:
                job.log("Scan stopped.")
                break
            job.stage = f"Checking {card['title']}"
            if not blocked_pages:
                try:
                    pc.card_details(card)
                except Blocked as e:
                    blocked_pages = True
                    job.log(str(e) + " Using set-table prices only from here.")
                except Exception as e:
                    job.log(f"Couldn't read details for {card['title']}: {e}")
            if eb.api_enabled:
                try:
                    card["ebay"] = eb.raw_listings(card, card.get("group", "TCG"))
                except Exception as e:
                    job.log(f"eBay listings lookup failed for {card['title']}: {e}")
            if settings.get("use_ebay_sold_scrape"):
                try:
                    card["ebay_sold"] = eb.sold_raw(card, card.get("group", "TCG"))
                except Exception as e:
                    job.log(f"eBay sold lookup failed for {card['title']}: {e}")
            analyze(card, settings, companies)
            card.pop("history_full", None)
            job.results.append(_public(card))
            job.done += 1

        job.results.sort(key=lambda c: c.get("score", 0), reverse=True)
        if job.results:
            job.recommendation = recommend(job.results, settings)
        job.stage = "Done"
        job.status = "done"
        job.log(f"Finished: {len(job.results)} cards analysed")
    except Exception as e:
        job.status = "error"
        job.error = str(e)
        job.stage = "Stopped"
        job.log(f"Error: {e}")
        if not isinstance(e, (RuntimeError, Blocked)):
            job.log(traceback.format_exc(limit=3))


def _public(card):
    """Trim history to what the page draws."""
    out = dict(card)
    hist = card.get("history") or {}
    out["history"] = {k: [[t, p] for t, p in v[-24:]] for k, v in hist.items() if k in ("raw", "psa_10")}
    return out
