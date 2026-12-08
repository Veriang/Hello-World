# Launch runbook (owner launch plan, 2026-12-08)

Everything below runs on **your computer** (or a server you control). The keys live in `.env` there, never in chat or git.
Nothing in this runbook orders stock, buys anything, publishes a product or starts ads.

## Phase 1: activate
1. Start the dashboard: see `README.md` → *Run locally*.
2. Read `docs/ACTIVATION_REVIEW.md`. Then go to **Settings → System activation**, tick all eight items and press Activate.
3. **CJ:** put `CJ_API_KEY=...` (or `CJ_ACCESS_TOKEN=...`) in `.env`. It's read only from the environment and never logged.
4. **Claude API**, in this order:
   1. At console.anthropic.com, set a monthly spend limit of $20 or less. If the console won't take that amount, load prepaid credits of $20 or less and turn auto-reload OFF.
   2. In the dashboard, go to **Settings → Claude API second limit** and record which one you did.
   3. Put `ANTHROPIC_API_KEY=...` in `.env` and restart.

   Until step 2 is recorded, every Claude call is refused.

## Phase 2: research (one product at a time)
1. `python scripts/cj_research.py --max-calls 150`
   - read-only;
   - US warehouses, US→US freight quotes, ≤7 days preferred;
   - prices $34.99–$59.99;
   - kill rules applied.
2. **Products** page → *Best 3 candidates*. For each: price, supplier cost, shipping, delivery days, gross margin, contribution before ads, break-even CPA, competition, supplier evidence outcome and flags.
3. For each candidate you consider, the system documents the supplier evidence (each finding has a source link and quote):
   - CJ policy pages are read during that same assessment, or recorded as unavailable with the reason;
   - items that can't be verified make the supplier INSUFFICIENT.
4. **First product:** open at least 3 sources and mark them *Passed* (or *Failed*, saying what the page really shows) on the product page.

## Phase 3: after you approve a product and supplier
1. Start the organic test from the product page. This is your approval, and it freezes the test plan.
2. The product page and the creative research brief are built (sources are recorded and permitted methods only).
3. Content is published only through accounts and methods you approve (content API, `agent:content`).
4. Real traffic and conversions are tracked. The test ends **GREEN / YELLOW / RED / PARKED** by the frozen rules.

No paid ads until you approve a frozen ad-test plan.

## Where the system stops itself
- Spending past the capital, touching the $100 reserve, or going over $20/month on Claude: refused.
- A complaint pattern or a failed spot-check on a product that is selling: sales pause.
- A rule change: activation switches off until you review again.
