# Development log

## 2026-12-08: Owner launch decisions ✅
- **CJ policy freshness:** a policy page counts only if it was read during the assessment (same day). Otherwise it is recorded as unavailable, with the reason. Running tests are not re-checked; reassessments and new launches are.
- **Spot-checks:** owner Passed/Failed per finding (migration 0008).
  - The first product needs 3 passes.
  - A failure invalidates the finding, makes the supplier INSUFFICIENT, and pauses sales if the product was selling or testing and launch was allowed before.
- **Evidence review:** source links, quotes, flags and the "automated checks don't prove truth" disclaimer appear on the product and approval pages.
- **Model tiers:** routine tasks use Haiku 5.5; supplier-risk and strategic analysis use Opus 5.5. Overrides are refused, and one $20 ceiling covers all models.
- **Second limit:** no Claude call until the owner records an Anthropic-side limit (console limit, or prepaid credits ≤$20 with auto-reload off).
- **Phase 2 view:** the best 3 candidates, ranked by supplier evidence, then US→US ≤7 days, then score. It shows actual cost, shipping, margins, competition and evidence.
- `docs/LAUNCH.md` runbook added. Review version is now `2026-12-08b`, so re-activation is required.
- 272 tests pass. All test data is SIMULATED.

## 2026-12-08: Evidence levels, product sales evidence, complaint counting, enforced Claude API limit ✅
- **Supplier evidence:**
  - new required item `product_order_count` (product scope only), with a minimum of 30. Fewer or unverifiable means INSUFFICIENT (limited);
  - product reviews: minimum 10 where reviews exist;
  - store-wide totals are refused or flagged as product orders;
  - the listing date is now context only (0 points, "never proof of sales");
  - each finding shows its sales-evidence hierarchy rank.
- **Evidence levels** (verified / limited / none) per item. ACCEPTABLE requires every required item VERIFIED.
  Fill-in guards: placeholders, repeat-only quotes, short policy quotes and future dates are refused.
- **CJ policy:** counts only when all of these hold:
  - a `fulfillment_role` of `cj_seller_fulfiller` is verified from an official CJ https source;
  - the policy is recorded for the product, with why it applies;
  - it was read within 90 days (proposed);
  - it is quoted.

  Otherwise it is LIMITED, with the reason.
- **Exceptions** now carry an explicit uncertainty statement (no evidence / limited evidence / red flags).
- **Complaints:**
  - the 3-in-30 rule counts distinct (order, category) problems;
  - duplicates count once;
  - splitting one problem across categories is refused;
  - each complaint needs a description and a reference to the original;
  - the originals are listed for review.
- **Creative research:** each sourced observation records platform, collection method (official API /
  licensed tool / permitted manual) and product or category. Scraping and automation methods are refused.
  New customer-language kinds were added. Missing sources are disclosed, and a disclosure is required when
  there are no competitor comments.
- **Claude API limit enforced** (`app/ai/`):
  - the budgeted client is the only path to the API (static test);
  - the maximum cost is reserved before each call; past $20/month, the capital or the reserve the call is refused unsent;
  - after the call it is settled from `usage`; an unknown outcome is charged in full;
  - spend is booked in the ledger;
  - unpriced features are refused;
  - SDK retries are off.
- Migration 0007 (ai_usage table, complaints.source_ref, creative_research.disclosures), tested upgrade →
  downgrade → upgrade → check.
- Activation review version `2026-12-08` (8 items). Earlier activations no longer count. **The system was not activated.**
- 260 tests pass.

## 2026-12-07 (b) — Sourced supplier evidence, rolling quality monitoring, creative research ✅
- Supplier evidence is now a findings store, with these rules:
  - each finding has URL, access date, exact quote, scope and verified/inferred/unavailable status;
  - AI summaries are refused;
  - a general CJ policy never satisfies a supplier policy;
  - verified numbers must appear in the quote;
  - inferred findings never count.
- Assessments are built only from findings.
- Scoring splits risk from uncertainty. Short history is weighted lower (5 points instead of 10, fewer than
  100 orders 10 instead of 15). The 30-point threshold is labelled provisional and unvalidated everywhere.
- Calibration report (Suppliers page): compares scores with real outcomes and can only suggest tightening.
  Thresholds are code constants.
- Quality monitoring:
  - safety → pause;
  - 2 different orders with quality complaints in any rolling 20 → pause;
  - 3 complaints in any rolling 30 → pause;
  - windows never reset;
  - a refunds/chargebacks/not-as-described increase opens an investigation flag (no pause);
  - categories tracked separately, including other_quality.
- Creative research brief (4 sections, sourced) and a strategy of at least 4 grounded hypotheses are required
  before the first video. Every video names its hypothesis, audience, emotion and CTA. Hooks too close to a
  competitor hook are refused. Results are reviewed against the hypothesis (only "inconclusive" below 30 visits).
  Cross-product learning report.
- Activation is versioned: a rules change switches the system off until it is reviewed again. Seven review items.
- CJ research now records sourced findings (keyword-based negative count = inferred).
- Migration 0006 (tested up/down). 208 tests passing.
- The system remains OFF.

## 2026-12-07 — Supplier risk, complaint pauses, traffic warning, content budget, CJ (read-only), activation ✅
- Supplier risk score (required vs where-available evidence, points, red flags) blocks organic launch unless
  ACCEPTABLE or an owner-approved exception. Replaces the earlier "supplier evidence" check.
- Complaint early warning: 2 quality-complaint orders in the first 10 delivered → auto-pause and notify;
  any safety complaint → pause and critical alert; owner-only resume; refunds and chargebacks separate.
- Traffic above 30% excluded is now a warning (flag, notify, investigate), never a rejection. The open
  investigation blocks RED. Bug found while documenting: a resolved flag would re-trigger on the next metrics
  update; fixed so it re-flags only if the share rises 5+ points.
- PARKED/extension diagnoses name the likely issue (product/creative/traffic/store conversion) and a next step.
- Content budget: `content.purchase` approvals within a $100 cap (pending requests included); owner marks
  bought; usage reporting with cost per video and per published creative; alert if usage exceeds purchases.
- Content API: performance and usage endpoints, footage-accuracy check and concept per video, 423 until activated.
- CJ API 2.0 client (endpoints verified in the official docs) — read-only allowlist, 1 request/s, 900/day.
  Research workflow `scripts/cj_research.py`: US warehouse, US→US freight, price grid $34.99–59.99 against the
  kill rules, reviews; saves candidates with a partial (INSUFFICIENT) supplier assessment. **Not yet run
  against the real API: no credentials provided.** Tested with a mocked API only.
- System activation (6 review items) + docs/ACTIVATION_REVIEW.md. Audit log redacts credentials.
- Dashboard: supplier assessment and exception request, customer-risk panel and resume, alerts on the overview,
  traffic warning resolution, content budget on Finance, activation in Settings.
- Migration 0005 (tested up/down). 166 tests passing.

## 2026-12-06 — Content system API + supplier evidence gate ✅
- Owner: no physical inspection; owner builds the AI content-production system.
- `/api/content` for that system: scoped token (hash in env), acts as `agent:content`, same provenance rules,
  returns UTM links per creative. Cannot approve/extend/spend/see finances (tested).
- Organic test start requires real evidence on supplier reliability + refund risk (proposed).
- 103 tests passing.

## 2026-12-06 — Organic rules revised: diagnosis, traffic quality, AI content ✅
- Confirmed: 250 genuine unique visitors, interest = 3 ATC / 2 checkouts / 1 purchase, PARKED status,
  one active product at a time.
- Funnel diagnosis separates bad product / marketing-or-store problem / not enough exposure /
  untrusted traffic. RED only from "bad product" after the extension, and only as a recommendation
  the owner confirms.
- Extensions now go through the approval queue (never automatic); rejecting one parks the product.
- Traffic quality: raw vs bot/duplicate/internal sessions; genuine visitors derived.
- Per-creative tracking with UTM links; metrics per platform and creative.
- Content provenance: media source + licence required; AI footage can't depict the product; AI label required.
- Product page quality review required before any RED.
- Parked products: history kept, only the owner can re-test.
- Migration 0004 (incl. status rename running→yellow). 97 tests; flow verified in a browser.
- Proposed, awaiting confirmation: data not trusted if > 30% of sessions excluded.

## 2026-12-06 — Organic-first validation ✅
- Owner chose focus categories: Home organization, Cleaning tools, Travel accessories.
- Owner rules for organic testing encoded (`app/organic/`, rules in `app/testing/rules.py`).
- GREEN / YELLOW / RED decision logic + PARKED for "still too little reach after the one extension".
- Content post log with repeat detection, cumulative per-platform metrics with mandatory source.
- Verified-purchase filter (test/cancelled/unpaid/fraud/non-organic/duplicate) ready for Shopify data.
- Paid test plans now require a GREEN organic result.
- Bug found by tests and fixed: cached relationship lists went stale inside a session (duplicate
  hooks were not detected and totals were read as zero); services now read from the DB.
- Migration 0003. 89 tests passing; organic flow verified in a browser.
- **Awaiting owner confirmation:** 250 visits = adequate traffic; interest = 3 ATC or 2 checkouts.

## 2026-12-06 — Owner kill rules, test planning, capital protection ✅
- `app/testing/rules.py`: owner rules as immutable code (version `owner-2026-12-06`).
- `app/testing/plan.py`: mandatory test plan (all 8 required figures + stop conditions),
  kill evaluator with no click/engagement inputs, scaling gate.
- `app/testing/service.py`: plan → approval → launch → cumulative results → automatic kill/inconclusive/
  scale-review; ledger settles the real spend and releases the rest; owner continuation exception (once,
  written evidence); re-test requires a justification; plan fingerprint detects tampering.
- Gate: $100 reserve protected (refunds exempt), $150 total experimental ads cap, including pending requests.
- Scoring knockouts now come from the owner's product kill rules (25% margin before ads, break-even CPA ≥ $15).
- Added: no real-money test on simulated products or products below 60% evidence confidence.
- Dashboard: plan-a-test on product page, test page, rules table in Settings, ad budget on Overview.
- Migration 0002 (tested up/down with existing rows). 71 tests passing; full flow verified in a browser.
- Docs: `docs/KILL_RULES.md`, `docs/PRODUCT_SELECTION.md`, budget updated.
- Owner confirmed $15 minimum break-even CPA (2026-12-06).
- **Awaiting owner confirmation:** 15-day max shipping, 5% refund / 5% complaint
  limits, "repeatable" = orders on ≥ 3 days, 60% evidence confidence, and the reading of the CPA rule.

## 2026-12-06 — Stage 1: Foundation ✅

### Built and tested (42 automated tests passing; dashboard verified in a real browser at phone width)
- **Permission gate** (`app/permissions.py`): 3 levels hardcoded in an immutable map; unknown actions
  denied; Level 3 blocked even with an approval; Level 2 approvals single-use and bound to the exact
  action + payload + amount; money re-checked at approval and execution.
- **Approval queue**: dashboard + API approve/reject, every decision audited.
- **Budget ledger** (`app/ledger.py`): integer cents; committed vs confirmed; revenue and pending
  payouts never counted as available capital; simulated entries excluded from totals.
- **Audit log**: append-only record of every gate decision and owner decision.
- **Unit economics** (`app/finance/unit_economics.py`): gross profit, contribution before/after ads,
  break-even CPA and ROAS, price-for-target-margin. Verified against a hand calculation.
- **Scoring engine v1** (`app/research/scoring.py`): 0–100, 11 weighted criteria, evidence required,
  confidence score, hard knockouts (prohibited categories, IP/safety flags, <10% margin, >15-day shipping).
- **Agent framework**: base agent acts only through the gate and only within its role; runs logged.
  Product Research agent (scores & persists) and CEO agent (deterministic daily brief).
- **Dashboard**: overview, research (add & score products), product report, approvals, finance,
  AI activity, settings (connection status, limits, permission matrix). Unbuilt sections say so.
- **Auth**: single owner, bcrypt, signed cookie, login rate limit.
- **Ops**: Alembic migrations, backup/restore script with integrity check, `.env.example`.

### Decisions
- Server-rendered dashboard inside FastAPI instead of a separate Next.js app (one deployable, cheaper).
- SQLite now, Postgres-ready. No Celery.
- Research engine designed around CJ API + Claude web research + owner evidence, because Meta Ad
  Library API excludes US commercial ads and TikTok/Google Trends/Amazon lack open APIs (see ARCHITECTURE.md).

### Pending / next (Stage 2)
- [ ] CJdropshipping adapter (needs `CJ_API_KEY`)
- [ ] Claude research agent with per-run and monthly cost caps (needs `ANTHROPIC_API_KEY`)
- [ ] Supplier comparison view (≥3 offers), competitor reports, daily top-10
- [ ] Record product test outcomes and compare to scores (learning loop)
- [ ] Owner UI to change budget cap (function exists; deliberately no UI yet)

### Blockers needing the owner
- API keys above.
- Business structure & US address questions (docs/BUSINESS_STRUCTURE.md).
