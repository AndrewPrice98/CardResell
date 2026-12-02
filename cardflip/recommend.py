"""Picks the one card to hunt for after a scan and explains why.

The Score ranks cards; the pick goes one step further and favours cards that
are safe as well as profitable: they still make money (or lose little) at a 9,
they sell often as a graded card, and their graded price isn't falling.
"""


def _money(v):
    return f"${v:,.2f}" if v is not None else "n/a"


def _pct(v):
    return f"{v:+.0f}%" if v is not None else "n/a"


def pick_score(card):
    """Score plus safety adjustments. Higher is better."""
    b = card.get("best") or {}
    if b.get("expected_profit", 0) <= 0:
        return None
    s = float(card.get("score") or 0)
    cost = b.get("total_cost") or 1
    p9 = b.get("profit_at_9")
    if p9 is not None:
        if p9 >= 0:
            s += 10                      # profitable even at a 9
        elif -p9 > 0.5 * cost:
            s -= 10                      # loses over half the money at a 9
    if card.get("thin_sales"):
        s -= 15                          # hard to sell, prices unreliable
    t = card.get("trend") or {}
    if (t.get("psa10_3m") or 0) < -15:
        s -= 8                           # graded price falling
    if b.get("fee_needs_quote"):
        s -= 3
    return s


def buy_limits(card, settings):
    """Break-even raw price, and the price that leaves a 30% return."""
    b = card.get("best") or {}
    if not b:
        return None, None
    p = float(settings.get("chance_of_top_grade", 0.4))
    keep = 1 - float(settings.get("selling_fee_percent", 13.25)) / 100
    ship = float(settings.get("shipping_per_card", 5))
    top = b.get("top_grade_price") or 0
    g9 = b.get("grade_9_price") or 0
    expected_sale = (p * top + (1 - p) * g9) * keep
    fixed = b.get("grading_fee", 0) + ship
    breakeven = expected_sale - fixed
    target = expected_sale / 1.3 - fixed
    return (round(breakeven, 2) if breakeven > 0 else None,
            round(target, 2) if target > 0 else None)


def _source(card):
    src = card.get("buy_source", "")
    return src[:1].lower() + src[1:] if src.startswith("Cheapest") else src


def _reasons(card, settings):
    b = card["best"]
    t = card.get("trend") or {}
    v = card.get("volume") or {}
    e = card.get("ebay") or {}
    sold = card.get("ebay_sold") or {}
    chance = round(float(settings.get("chance_of_top_grade", 0.4)) * 100)
    keep = 1 - float(settings.get("selling_fee_percent", 13.25)) / 100
    reasons, risks = [], []

    # Money
    reasons.append(
        f"Profit: raw copies cost about {_money(card.get('buy_price'))} "
        f"({_source(card)}). With {card['best_company']} grading "
        f"({_money(b['grading_fee'])}) and shipping, you're in for about {_money(b['total_cost'])}. "
        f"A {b['top_grade']} sells for about {_money(b['top_grade_price'])} "
        f"({_money(b['top_grade_price'] * keep)} after selling fees). That's an expected profit of "
        f"{_money(b['expected_profit'])}, a {b['roi_percent']:.0f}% return, assuming a {chance}% chance of the top grade.")

    # Downside
    p9 = b.get("profit_at_9")
    if p9 is not None:
        if p9 >= 0:
            reasons.append(f"Low risk: even if it only grades a 9, you still make about {_money(p9)}.")
        elif -p9 <= 0.25 * b["total_cost"]:
            reasons.append(f"Limited downside: a 9 loses only about {_money(-p9)}, small next to the "
                           f"{_money(b['profit_at_10'])} profit at a 10.")
        else:
            risks.append(f"A 9 loses about {_money(-p9)}, so only buy copies that look clean "
                         f"(centering, corners, edges, surface).")

    # Trend
    r3, g3 = t.get("raw_3m"), t.get("psa10_3m")
    if g3 is not None and r3 is not None and g3 > r3 + 5:
        reasons.append(f"Widening gap: over 3 months the PSA 10 price moved {_pct(g3)} while raw moved {_pct(r3)}, "
                       f"so grading adds more value than before.")
    elif g3 is not None and g3 > 5:
        reasons.append(f"Rising demand: the PSA 10 price is up {_pct(g3)} over 3 months.")
    elif g3 is not None and g3 < -15:
        risks.append(f"The PSA 10 price is down {_pct(g3)} over 3 months. Profit may shrink by the time it comes back from grading.")
    if r3 is not None and r3 < -10 and (g3 is None or g3 > -5):
        reasons.append(f"Cheaper to buy: raw copies fell {_pct(r3)} over 3 months while graded prices held.")

    # Liquidity
    g_vol = v.get("psa_10_per_month")
    if g_vol is not None and g_vol >= 4:
        reasons.append(f"Easy to sell: about {g_vol:g} PSA 10 copies sell each month.")
    elif card.get("thin_sales"):
        risks.append(f"Only about {g_vol:g} PSA 10 sales a month. It could take a while to sell, "
                     f"and the price is based on few sales.")
    raw_vol = v.get("raw_per_month") or sold.get("sold_30d")
    if raw_vol and raw_vol >= 10:
        reasons.append(f"Easy to find: about {raw_vol:g} raw copies change hands each month, so you can be picky about condition.")
    if e.get("count"):
        reasons.append(f"{e['count']} raw copies are listed on eBay right now, from {_money(e.get('lowest'))}.")

    if b.get("fee_needs_quote"):
        risks.append("The graded value is above your highest fee tier. Get a grading quote first.")
    if card.get("buy_source", "").startswith("PriceCharting"):
        risks.append("The buy price is a market average, not a live listing. Add eBay keys in Settings to see real asking prices.")
    return reasons, risks


def recommend(results, settings):
    ranked = [(pick_score(c), c) for c in results]
    ranked = [(s, c) for s, c in ranked if s is not None]
    if not ranked:
        return {"title": None,
                "summary": "No card in this scan looks profitable after fees. Try other sets, "
                           "a different price range, or check your fee settings."}
    ranked.sort(key=lambda x: x[0], reverse=True)
    best = ranked[0][1]
    b = best["best"]
    reasons, risks = _reasons(best, settings)
    breakeven, target = buy_limits(best, settings)

    summary = (f"Hunt for raw copies of {best['title']} ({best.get('set', '')}) and send them to "
               f"{best['best_company']} for a {b['top_grade']}.")
    if target:
        summary += f" Aim to pay under {_money(target)} per copy, and never more than {_money(breakeven)}."

    runners = []
    for s, c in ranked[1:3]:
        cb = c["best"]
        note = f"{_money(cb['expected_profit'])} expected profit with {c['best_company']} ({cb['roi_percent']:.0f}% return)"
        if c.get("thin_sales"):
            note += ", but sells rarely"
        elif (cb.get("profit_at_9") or -1) >= 0:
            note += ", still profitable at a 9"
        runners.append({"title": c["title"], "set": c.get("set", ""), "url": c.get("url"), "note": note})

    why_not_top_score = None
    top_by_score = max(results, key=lambda c: c.get("score") or 0)
    if top_by_score is not best and (top_by_score.get("best") or {}).get("expected_profit", 0) > 0:
        bits = []
        if top_by_score.get("thin_sales"):
            bits.append("it sells rarely")
        if ((top_by_score.get("best") or {}).get("profit_at_9") or 0) < 0 and (b.get("profit_at_9") or 0) >= 0:
            bits.append("it loses money at a 9")
        if ((top_by_score.get("trend") or {}).get("psa10_3m") or 0) < -15:
            bits.append("its graded price is falling")
        why_not_top_score = (f"{top_by_score['title']} has a higher Score, but this pick is safer"
                             + (f": {', '.join(bits)}." if bits else "."))

    return {
        "title": best["title"], "set": best.get("set", ""), "url": best.get("url"),
        "image": best.get("image", ""), "grader": best["best_company"], "top_grade": b["top_grade"],
        "expected_profit": b["expected_profit"], "roi_percent": b["roi_percent"],
        "buy_price": best.get("buy_price"), "target_price": target, "breakeven_price": breakeven,
        "summary": summary, "reasons": reasons, "risks": risks,
        "why_not_top_score": why_not_top_score, "runners_up": runners,
        "ebay_url": (best.get("ebay") or {}).get("lowest_url"),
    }
