# Card Flip Finder

Finds **raw (ungraded) trading cards that are worth sending in for grading**.
Pick TCG (Pokemon, Magic, Yu-Gi-Oh!, One Piece, Lorcana), NFL, Baseball, or
search for anything else. The program scans the most popular sets, then ranks
cards by:

* **Expected profit**: graded sale price minus raw price, grading fee, shipping and selling fees.
  Worked out for PSA 10, BGS 9.5, CGC 10 and SGC 10, using your own estimate of the chance of getting the top grade.
* **Price trend**: raw and PSA 10 price change over the last 1 and 3 months.
* **Sales volume**: PSA 10 sales a month, so you can sell once it comes back graded.

These are combined into a 0-100 **Score**. Every column can be sorted, and clicking a card shows the full breakdown.

When a scan finishes, a **Top pick** panel names the one card to hunt for. It shows the most you should pay,
which grader to use, a written justification (profit, downside at a 9, price trend, how easy it is to buy and sell),
the risks to watch out for, and two backup picks. The top pick favours safe cards (still fine at a 9, sells often)
over the highest raw Score.

### Card comps

The **Card comps** tab looks up any card by name. Pick the exact match, and you get:

* a summary for every grade (raw, PSA 10, 9.5, 9, 8 … BGS, CGC, SGC, TAG): current value, median, low/high, sales in the last 30 days, last sale
* the actual recent sold listings for each grade, with date, title, price and a link to the sale (odd prices are flagged as possible outliers)
* a quick verdict on whether a raw copy is worth grading, using those real sale prices
* the cheapest raw copy on eBay right now (with eBay keys) and a link to eBay's sold search

## Setup (once)

1. Install Python 3.10 or newer from https://www.python.org (on Windows, tick **"Add Python to PATH"**).
2. Open a terminal in this folder and run:

   ```
   pip install -r requirements.txt
   ```

## Run

* Windows: double-click `run_windows.bat`
* Mac / Linux: `./run_mac_linux.sh` (or `python3 app.py`)

Your browser opens at http://127.0.0.1:5000. Press Ctrl+C in the terminal to stop.

## How to use

1. **Pick a category.** For TCG, also pick the game. The 5 most popular sets are ticked;
   tick or untick any you like. Use **Other (search)** to look up any player, card or set.
2. **Set filters.** Raw price range, minimum profit, which graders to compare.
3. **Scan.** A scan of 5 sets takes about 1-2 minutes (the program waits between requests to be polite to the sites).
   Results appear as each card is checked. **Download CSV** saves them for Excel or Google Sheets.

## Data sources

| Source | What it gives | Needs |
|---|---|---|
| PriceCharting / SportsCardsPro pages | Raw + every graded price, 24-month history, sales volume | Nothing (on by default) |
| PriceCharting / SportsCardsPro API | Same prices, more reliable | Paid API token from their sites |
| eBay Browse API | Cheapest raw copy listed right now (used as your buy price) | Free keys from https://developer.ebay.com |
| eBay sold listings page | Raw copies sold in the last 30 days | Nothing, but eBay often blocks automated visits |

Add keys in **Settings** in the web page. They are stored in `settings.json` in this folder;
don't share that file.

### Getting free eBay keys
1. Sign in at https://developer.ebay.com and create an application keyset (**Production**).
2. Copy the **App ID (Client ID)** and **Cert ID (Client Secret)** into Settings.

## Settings you should check

* **Grading fees.** Defaults are rough. Graders change prices often, so update the fee tiers
  (`max card value:fee`) to match the service level you actually use.
* **Chance of top grade.** Defaults to 40%. Most raw cards don't get a 10. Be honest here:
  look at the "If it's a 9" column, since a card that loses money at a 9 is a gamble.
* **Selling fees** (default 13.25%, eBay) and **shipping + insurance per card**.

## Things to know

* Prices are market estimates, not guarantees. Check the card's condition (centering, corners,
  surface, edges) before buying it to grade.
* Cards tagged **thin** sell less than once a month as PSA 10, so their prices and trends are less reliable.
* Pages are cached for 12 hours (`cache.sqlite3`), so a second scan of the same sets is fast.
  Delete that file to force fresh data.
* If a site blocks requests, the activity log says so and the scan carries on with whatever data it has.
  Waiting a while or adding an API key usually fixes it.
* Please respect the sites' terms of use: keep the delay between requests and don't run scans non-stop.
