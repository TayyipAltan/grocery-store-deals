# Grocery Store Deals

**Goal: to keep track of prices of frequently bought items and signal whenever there is a sale**

A multimodal retail intelligence platform that aggregates promotions from local grocery stores, social media posts, and digital flyers, normalizes products, tracks historical pricing, and provides personalized deal alerts.

## Idea

The focus is on **local grocery stores** — the differentiating factor from existing solutions, which largely cover major national chains only.

- Track upcoming deals from local grocery stores by ingesting promotions posted on their social media and digital flyers
- A dashboard (Streamlit) surfaces all tracked stores and current deals in one place
- For a personalized list of frequently bought items, receive alerts whenever a relevant deal appears

## Methodology

- **OCR / VLMs** — extract deal information (product, price, dates) from images posted on store socials; attach a confidence score to each extracted price
- **Automated alerts** — notify when a tracked item goes on sale, with context: e.g. *"Chicken is 23% below its 6-month average price"*
- **Historical price tracking** — normalize product names across sources and maintain a price history to power meaningful comparisons

## Plan

1. **Finish extraction pipeline** — hand-code the Gemini-based extraction (`notebooks/4_gemini_extraction.ipynb`), since it currently gives the best results.
2. **Label ground truth** — hand-verify product/price/date on a small set (~30-50) of flyer/post images to enable measuring accuracy.
3. **Build an evaluation pipeline** — score extraction against the labeled set (field-level precision/recall, price accuracy) so prompt and pipeline changes are measurable rather than judged by feel.
4. **Iterate on prompts/schema** — use the eval harness to tune extraction until accuracy is acceptable.
5. **Product normalization & dedup** — match equivalent products across stores/sources (e.g. "Chicken Breast 1kg" vs. "Poulet Poitrine") so prices are comparable.
6. **Price history storage schema** — persist extracted deals over time (store/product/price/date) to power historical comparisons.
7. **Alerting logic & delivery** — compare current deals against history (e.g. "23% below 6-month average") and decide on a notification channel (email, push, or dashboard-only).
8. **Instagram scraper** — automate ingestion of store posts; check official API options vs. scraping for reliability and ToS risk before committing.
9. **Scheduling/orchestration** — run scraper, extraction, and eval on a recurring schedule instead of manually via notebooks.
10. **Dashboard/app (Streamlit)** — surface tracked stores and current deals once the pipeline behind it is trustworthy.
11. **Cost & drift monitoring** — track Gemini API spend and watch for accuracy drift as flyer formats vary across stores over time.
