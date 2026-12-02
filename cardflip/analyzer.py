"""Profit maths and the flip score.

For each grading company:
  cost        = raw buy price + grading fee + shipping
  profit at 10 = top-grade price after selling fees - cost
  profit at 9  = grade-9 price after selling fees - cost
  expected     = chance_of_top_grade * profit at 10 + (1 - chance) * profit at 9

The chance of a 10 is your own estimate (Settings). A card that only makes
money at a 10 is risky; the "profit at 9" column shows that risk.
"""

# Top grade you can realistically hope for at each company. BGS 10 (Pristine)
# is very rare, so BGS uses 9.5 Gem Mint (PriceCharting "Grade 9.5").
TOP_GRADE_KEY = {"PSA": "psa_10", "BGS": "grade_9_5", "CGC": "cgc_10", "SGC": "sgc_10"}
TOP_GRADE_LABEL = {"PSA": "PSA 10", "BGS": "BGS 9.5", "CGC": "CGC 10", "SGC": "SGC 10"}
THIN_SALES_PER_MONTH = 1.0


def grading_fee(tiers, declared_value):
    """Fee for the cheapest tier that covers the card's graded value."""
    tiers = sorted(tiers, key=lambda t: t[0])
    for max_value, fee in tiers:
        if declared_value <= max_value:
            return float(fee), False
    return float(tiers[-1][1]), True  # above every tier: call the grader for a quote


def pct_change(points, months_back):
    if not points or len(points) <= months_back:
        return None
    old = points[-1 - months_back][1]
    new = points[-1][1]
    if not old:
        return None
    return round((new - old) / old * 100, 1)


def analyze(card, settings, companies):
    prices = card.get("prices", {})
    market_raw = prices.get("raw")
    ebay = card.get("ebay") or {}

    # What you'd pay: the cheapest real eBay listing if it looks sane, else market price
    buy_price, buy_source = market_raw, "PriceCharting market price"
    lowest = ebay.get("lowest")
    if lowest and (not market_raw or lowest >= 0.5 * market_raw):
        buy_price, buy_source = lowest, "Cheapest eBay listing"
    card["buy_price"] = buy_price
    card["buy_source"] = buy_source

    p10 = float(settings.get("chance_of_top_grade", 0.4))
    sell_keep = 1 - float(settings.get("selling_fee_percent", 13.25)) / 100
    ship = float(settings.get("shipping_per_card", 5))
    g9 = prices.get("grade_9")

    results = {}
    for name in companies:
        conf = settings["grading_companies"].get(name)
        if not conf or not conf.get("enabled", True):
            continue
        top = prices.get(TOP_GRADE_KEY[name])
        if not buy_price or not top or not conf.get("tiers"):
            continue
        fee, over = grading_fee(conf["tiers"], top)
        cost = buy_price + fee + ship
        profit10 = top * sell_keep - cost
        profit9 = (g9 * sell_keep - cost) if g9 else -cost
        expected = p10 * profit10 + (1 - p10) * profit9
        results[name] = {
            "top_grade": TOP_GRADE_LABEL[name],
            "top_grade_price": round(top, 2),
            "grade_9_price": round(g9, 2) if g9 else None,
            "grading_fee": round(fee, 2),
            "fee_needs_quote": over,
            "total_cost": round(cost, 2),
            "profit_at_10": round(profit10, 2),
            "profit_at_9": round(profit9, 2),
            "expected_profit": round(expected, 2),
            "roi_percent": round(expected / cost * 100, 1) if cost else None,
        }
    card["grading"] = results
    best = max(results.items(), key=lambda kv: kv[1]["expected_profit"]) if results else None
    card["best_company"] = best[0] if best else None
    card["best"] = best[1] if best else None

    hist = card.get("history") or {}
    card["trend"] = {
        "raw_1m": pct_change(hist.get("raw"), 1),
        "raw_3m": pct_change(hist.get("raw"), 3),
        "psa10_1m": pct_change(hist.get("psa_10"), 1),
        "psa10_3m": pct_change(hist.get("psa_10"), 3),
    }
    graded_vol = (card.get("volume") or {}).get("psa_10_per_month")
    card["thin_sales"] = graded_vol is not None and graded_vol < THIN_SALES_PER_MONTH
    card["score"] = flip_score(card)
    return card


def flip_score(card):
    """0-100. Half profit (ROI), a quarter rising prices, a quarter PSA 10 sales volume."""
    best = card.get("best")
    if not best or best["expected_profit"] <= 0:
        return 0
    roi = max(0.0, min(best["roi_percent"] or 0, 200)) / 200 * 50

    t = card.get("trend", {})
    moves = [v for v in (t.get("raw_3m"), t.get("psa10_3m")) if v is not None]
    trend = 12.5
    if moves:
        avg = max(-50.0, min(50.0, sum(moves) / len(moves)))
        trend = (avg + 50) / 100 * 25

    # Liquidity of the graded card you'll be selling (PSA 10 sales a month).
    vol = card.get("volume", {})
    per_month = vol.get("psa_10_per_month")
    if per_month is None:
        volume = 8  # unknown: neutral-low
    else:
        volume = min(per_month, 20) / 20 * 25
    return round(roi + trend + volume)
