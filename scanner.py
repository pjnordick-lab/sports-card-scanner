"""
Sports Card Deal Scanner
Scans active eBay listings in sports card categories,
compares each against recent sold prices (via Trawl),
and pings Discord when a deal is found.
"""

import os
import base64   
import requests
import statistics
from datetime import date, timedelta

# ─── CONFIG ───────────────────────────────────────────────────────────────────
# eBay leaf category IDs for sports cards.
# Find more at: https://trawl.dev → /categories → search "sports cards"
# Add or remove freely — each ID is one sub-category.
CATEGORY_IDS = [
    22001,   # Sports Trading Cards > Baseball
    22002,   # Sports Trading Cards > Basketball
    22003,   # Sports Trading Cards > Football
    22004,   # Sports Trading Cards > Hockey
    22005,   # Sports Trading Cards > Soccer
    22006,   # Sports Trading Cards > Multi-Sport
    22007,   # Sports Trading Cards > Other
]

# Only flag listings priced below this (avoids noise on $5k cards)
MAX_LISTING_PRICE = 500

# Flag as "deal" if active price is below this fraction of sold median
DEAL_THRESHOLD = 0.80   # 80% of median = deal

# Minimum number of comparable sales needed before trusting the median
MIN_SALES = 3

# How many active listings to check per category per run
LISTINGS_PER_CATEGORY = 50

# Days of sold history to look at
SOLD_LOOKBACK_DAYS = 30
# ──────────────────────────────────────────────────────────────────────────────

EBAY_API = "https://api.ebay.com/buy/browse/v1"
TRAWL_API = "https://api.trawl.dev/ebay/v1"


def get_ebay_token():
    """Exchange client credentials for an eBay OAuth access token."""
    client_id = os.environ["EBAY_CLIENT_ID"]
    client_secret = os.environ["EBAY_CLIENT_SECRET"]
    credentials = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    r = requests.post(
        "https://api.ebay.com/identity/v1/oauth2/token",
        data={
            "grant_type": "client_credentials",
                        "scope": "https://api.ebay.com/oauth/api_scope",   
        },
        headers={
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=15,
    )
        if r.status_code != 200:
        print(f"TOKEN ERROR {r.status_code}: {r.text}")
        r.raise_for_status()
    return r.json()["access_token"]      


def fetch_active_listings(token, category_id):
    """Get active Buy-It-Now listings in a category."""
    r = requests.get(
        f"{EBAY_API}/item_summary/search",
        params={
            "category_ids": category_id,
            "limit": LISTINGS_PER_CATEGORY,
            "sort": "newlyListed",
            "filter": f"price:[1..{MAX_LISTING_PRICE}]",
        },
        headers={
            "Authorization": f"Bearer {token}",
            "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("itemSummaries", [])


def fetch_sold_prices(title_words, category_id):
    """Search Trawl for recent sold comps matching the listing title."""
    date_to = date.today().isoformat()
    date_from = (date.today() - timedelta(days=SOLD_LOOKBACK_DAYS)).isoformat()

    r = requests.get(
        f"{TRAWL_API}/sold",
        params={
            "query": title_words,
            "category": category_id,
            "date_from": date_from,
            "date_to": date_to,
            "max_pages": 5,  # up to 500 results
        },
        headers={"x-api-key": os.environ["TRAWL_API_KEY"]},
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("results", [])


def extract_title_words(title):
    """Pull key words from a listing title for matching (drop filler)."""
    stop = {"the", "a", "an", "of", "in", "for", "and", "or", "new", "mint"}
    words = [w for w in title.lower().split() if w not in stop and len(w) > 1]
    # Use first 5 meaningful words to keep the query focused
    return " ".join(words[:5])


def send_discord(message):
    """Send a message to the Discord webhook."""
    requests.post(
        os.environ["DISCORD_WEBHOOK"],
        json={"content": message},
        timeout=10,
    )


def main():
    token = get_ebay_token()
    deals_found = []

    for cat_id in CATEGORY_IDS:
        try:
            listings = fetch_active_listings(token, cat_id)
        except Exception as e:
            print(f"  [skip] category {cat_id}: {e}")
            continue

        for item in listings:
            price = item.get("price", {}).get("value")
            title = item.get("title", "")
            url = item.get("itemWebUrl", "")
            condition = item.get("itemCondition", "unknown")

            if not price or price < 1:
                continue

            # Get comparable sales
            try:
                sold = fetch_sold_prices(extract_title_words(title), cat_id)
            except Exception:
                continue

            prices = [s["sale_price"] for s in sold if s.get("sale_price")]
            if len(prices) < MIN_SALES:
                continue

            median = statistics.median(prices)
            ratio = price / median

            if ratio <= DEAL_THRESHOLD:
                deals_found.append(
                    f"🔥 **{title}**\n"
                    f"   Asking: **${price:.2f}** | Sold median: ${median:.2f} "
                    f"({len(prices)} sales) | {condition}\n"
                    f"   {url}"
                )

    # Report
    if deals_found:
        msg = f"🏈 **Sports Card Deals** ({len(deals_found)} found)\n\n" + "\n\n".join(deals_found)
    else:
        msg = "✅ Scan complete — no deals below threshold this run."

    send_discord(msg[:1900])  # Discord limit 2000 chars
    print(msg)


if __name__ == "__main__":
    main()   
