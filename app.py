"""Card Flip Finder - run this file, then use the page that opens in your browser.

    python app.py            (opens http://127.0.0.1:5000)
    python app.py --port 8080 --no-browser
"""
import argparse
import csv
import io
import threading
import webbrowser

from flask import Flask, Response, jsonify, render_template, request

from cardflip import comps, config, scanner
from cardflip.http import Blocked, Fetcher
from cardflip.pricecharting import CATEGORIES, PriceChartingClient

app = Flask(__name__)
app.json.sort_keys = False  # keep settings in their natural order


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/categories")
def categories():
    return jsonify([{"key": k, **v} for k, v in CATEGORIES.items()])


@app.get("/api/sets")
def sets():
    key = request.args.get("category", "")
    if key not in CATEGORIES:
        return jsonify({"error": "Unknown category"}), 400
    s = config.load()
    pc = PriceChartingClient(Fetcher(delay=float(s["request_delay_seconds"]),
                                     cache_hours=float(s["cache_hours"])), s)
    try:
        found = pc.popular_sets(key)
    except Blocked as e:
        return jsonify({"error": str(e), "sets": []}), 200
    except Exception as e:
        return jsonify({"error": f"Couldn't load sets: {e}", "sets": []}), 200
    return jsonify({"sets": found, "default_count": int(s["sets_to_scan"])})


@app.post("/api/scan")
def start_scan():
    job = scanner.start(request.get_json(force=True) or {})
    return jsonify({"id": job.id})


@app.get("/api/scan/<job_id>")
def scan_status(job_id):
    job = scanner.JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Scan not found"}), 404
    return jsonify(job.to_dict())


@app.post("/api/scan/<job_id>/stop")
def scan_stop(job_id):
    job = scanner.JOBS.get(job_id)
    if job:
        job.cancelled = True
    return jsonify({"ok": True})


@app.get("/api/scan/<job_id>/csv")
def scan_csv(job_id):
    job = scanner.JOBS.get(job_id)
    if not job:
        return "Scan not found", 404
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Score", "Card", "Set", "Buy price", "Buy price source", "Best grader",
                "Expected profit", "ROI %", "Profit at 10", "Profit at 9", "Top grade price",
                "Raw 3m %", "PSA10 3m %", "PSA10 sales/month", "Raw sales/month",
                "eBay raw sold 30d", "eBay cheapest raw", "PriceCharting link", "eBay listing"])
    for c in job.results:
        b = c.get("best") or {}
        t = c.get("trend") or {}
        v = c.get("volume") or {}
        e = c.get("ebay") or {}
        sold = c.get("ebay_sold") or {}
        w.writerow([c.get("score"), c.get("title"), c.get("set"), c.get("buy_price"), c.get("buy_source"),
                    c.get("best_company"), b.get("expected_profit"), b.get("roi_percent"),
                    b.get("profit_at_10"), b.get("profit_at_9"), b.get("top_grade_price"),
                    t.get("raw_3m"), t.get("psa10_3m"), v.get("psa_10_per_month"), v.get("raw_per_month"),
                    sold.get("sold_30d"), e.get("lowest"), c.get("url"), e.get("lowest_url")])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=card-flips-{job_id}.csv"})


@app.get("/api/comps/search")
def comps_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"matches": [], "notes": ["Type a card name."]})
    return jsonify(comps.search(q, request.args.get("where", "both")))


@app.get("/api/comps")
def comps_lookup():
    url = request.args.get("url", "")
    if not url.startswith(("https://www.pricecharting.com/", "https://www.sportscardspro.com/")):
        return jsonify({"error": "Pick a card from the search results."}), 400
    try:
        return jsonify(comps.lookup(url, fresh=request.args.get("fresh") == "1"))
    except Blocked as e:
        return jsonify({"error": str(e)}), 200
    except Exception as e:
        return jsonify({"error": f"Couldn't load comps: {e}"}), 200


@app.get("/api/settings")
def get_settings():
    return jsonify(config.public_view(config.load()))


@app.post("/api/settings")
def set_settings():
    incoming = request.get_json(force=True) or {}
    for k in config.SECRET_KEYS:  # masked value means "unchanged"
        if incoming.get(k) == "********":
            incoming.pop(k)
    saved = config.save(incoming)
    return jsonify(config.public_view(saved))


def main():
    ap = argparse.ArgumentParser(description="Find raw trading cards worth grading.")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"Card Flip Finder running at {url}  (Ctrl+C to quit)")
    app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
