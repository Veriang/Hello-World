# Activation review (final, review version `2026-12-08b`)

The system is **OFF**. It does not activate itself, and nothing in this change activates it.

While it is off:
- the content API answers `423 Locked`;
- unattended CJ research refuses to run. You can still start a run yourself with `scripts/cj_research.py`;
- agents cannot call the Claude API (only you can, and only inside the enforced limit).

The money and approval rules below apply **whether the system is on or off**.

**To activate:** go to Settings → System activation, tick all eight items, then press Activate. The audit log records it.

The activation is tied to the review version. This review replaces `2026-12-08`, so any earlier activation no longer counts. If any rule changes later, the version changes and the system **switches itself off** until you review again. It never switches itself on.

Values marked **(proposed)** are my estimates and need your confirmation. They also appear on the Settings page.

**What changed since `2026-12-08` (your launch decisions):**
- CJ policy pages count only if read **during this assessment** (same day). If the page can't be opened, record it as unavailable with the reason. Products already in a test are not re-checked; the next reassessment or new product launch re-checks.
- You spot-check at least 3 findings yourself before the **first** product can be approved.
- Approval screens show every source link and quote, plus automatic flags for suspicious, inconsistent or unverifiable evidence. The screen states plainly that automated checks do not prove a source is truthful.
- A failed spot-check invalidates that finding, so the supplier becomes INSUFFICIENT until it is re-documented. If the product was being sold or tested and the failure changes its risk, sales pause.
- Model tiers: Haiku 5.5 for routine work (research organisation, content planning, scripts, reporting, analytics), Opus 5.5 for supplier-risk and strategic analysis. A task's model can't be overridden. One $20/month ceiling covers all models.
- No Claude API call is made until you confirm an independent Anthropic-side limit (Settings → Claude API second limit).
- AI spend is confirmed as coming out of the $500, never the $100 reserve.
- Phase 2: the products page shows the best 3 candidates, ranked by supplier evidence, then US→US delivery in 7 days or less, then score.

**Changed in `2026-12-08` (since `2026-12-07b`):**
- thin product history is INSUFFICIENT;
- each evidence item now has an evidence level;
- CJ policy counts only when CJ's role is verified;
- listing age is context only;
- distinct-problem complaint counting;
- research collection methods and disclosures;
- the Claude API limit is enforced.

---

## 1. Supplier scoring and evidence rules (`app/suppliers/risk.py`, `app/suppliers/evidence.py`)

**Outcomes (your definitions):**

| Outcome | Meaning | Can launch? |
|---|---|---|
| INSUFFICIENT | Required evidence is missing (**no evidence**) or real but not enough (**limited evidence**) | Only with your written exception, which states the uncertainty |
| CONCERNING | Verified evidence shows meaningful risk: a red flag, or more than 30 points | Only with your written exception |
| ACCEPTABLE | **Every required item is VERIFIED** and meets the minimums | Yes (organic test only) |

**Evidence levels.** These are shown per item on the product page; the outcome reasons list "NO evidence" and "LIMITED evidence" separately.

| Level | Meaning | Examples |
|---|---|---|
| VERIFIED | Directly supported by a reliable source and meets the minimum | rating quoted from the supplier profile |
| LIMITED | Real, but not enough to establish reliability | only inferred, below a minimum, small review sample, wrong scope, CJ policy not shown to apply, stale policy |
| NONE | Cannot be found or verified | no finding, or recorded as unavailable |

**Filling every field does not make a supplier ACCEPTABLE.** The code refuses:
- placeholder values or quotes (n/a, unknown, none, not found, tbd, ...);
- a quote that only repeats the value;
- a number that doesn't appear in the quote;
- a policy without its actual wording (at least 40 characters);
- a future date.

**Thin product history (your decision):**
- **Fewer than 30 documented orders of this specific product** → INSUFFICIENT (limited evidence), not CONCERNING.
- **No verifiable product order volume** → INSUFFICIENT.
- **Fewer than 10 product reviews, where reviews exist** → INSUFFICIENT (limited). If a listing genuinely has no reviews (recorded as unavailable, with where it was searched), that adds 5 uncertainty points instead.
- **The supplier's store-wide order total is never product orders.** A product order count must be product-scoped, and can't come from a supplier profile or supplier reviews. If it equals the store-wide total, it is marked LIMITED as "looks like store orders".
- **Exceptions:** your exception request shows exactly what is not known ("NO EVIDENCE for: ...", "LIMITED EVIDENCE: ...", red flags, "Approving accepts this uncertainty"), on the product page and in the approval itself. It still needs your explicit approval.

**Sales evidence hierarchy.** Each finding shows its rank. Sales volume is never estimated from listing age.

| Rank | Evidence |
|---|---|
| 1 | Verified product-specific order volume (CJ listing or API) |
| 2 | Product reviews with dates and purchase indicators (`verified_purchase_reviews` is recorded, not scored) |
| 3 | Verified supplier sales history for the exact product (supplier statement / other credible source) |
| 4 | Listing age: **context only, 0 points**, labelled "never proof of sales" |

**The 30-point threshold and every weight are provisional and unvalidated.** The dashboard says this next to every score.

| Factor | Kind | Points |
|---|---|---|
| Rating below 4.0 | risk | 30, **red flag** |
| Rating 4.0–4.49 | risk | 10 |
| More than 10% of reviews mention damage, defects, poor materials or "not as described" | risk | 30, **red flag** |
| 5–10% of reviews mention those problems | risk | 15 |
| On-time fulfillment below 85% | risk | 25, **red flag** |
| On-time fulfillment 85–89% | risk | 15 |
| Response rate below 80% | risk | 10 |
| Fewer than 100 supplier (store-wide) orders | uncertainty | 10 |
| 100–999 supplier orders | uncertainty | 5 |
| 30–99 orders of this product | uncertainty | 10 |
| 100–299 orders of this product | uncertainty | 5 |
| Fewer than 20 product reviews (10–19) | uncertainty | 10 |
| Latest review older than 90 days | uncertainty | 10 |
| Latest review date unknown | uncertainty | 5 |
| A "where available" item explained as unavailable | uncertainty | 5 |
| Listing age | context | 0 |

**Your earlier example, under the new rules:** "800 orders, 2 months listed, 12 reviews, 1 mentions a quality problem".
- If the 800 is the supplier's store total and nothing documents orders of *this* product, the result is **INSUFFICIENT**. It used to be CONCERNING.
- With 40 verified product orders it is **CONCERNING** (40 points): 15 risk (1 of 12 reviews, labelled SMALL SAMPLE) plus 25 uncertainty (5 store orders, 10 product orders, 10 reviews).
- The 2 months of listing age scores nothing.

**Learning without loosening (`app/suppliers/calibration.py`, Suppliers page):** unchanged.
- It compares scores with complaint and refund rates once a product has 20 or more delivered orders.
- It can only suggest tightening.
- Thresholds are code constants.

## 2. Ongoing quality monitoring (`app/customers/complaints.py`)

**Automatic PAUSE of new sales. Never automatic termination.**

| Trigger | Action |
|---|---|
| Any safety complaint | Immediate pause + CRITICAL alert |
| 2 **different orders** with quality complaints within any 20 consecutive delivered orders | Pause + alert |
| 3 **distinct** quality complaints within any 30 consecutive delivered orders, even from the same order | Pause + alert |
| Significant increase in refunds, chargebacks or not-as-described complaints | **Investigation flag** + alert. Sales continue unless a pause rule triggers |

**How complaints are counted (your decision):**
- One complaint = one **(order, category)** problem.
- Your example of damaged + poor materials + appearance mismatch on one order **counts as 3** for the 30-order rule. It is still one order for the 20-order rule.
- Duplicate reports of the same problem (same order, same category) count once.
- **No splitting:** a second category on the same order with the same description is refused. Each category must describe a distinct problem. *Limitation:* this catches identical wording, not a reworded split; your review of the originals is the backstop.
- Every complaint needs:
  - the problem as the customer reported it (at least 10 characters);
  - a reference to the original and its evidence (ticket, email id, photo link).
- All originals are kept. The product page lists them, marking duplicates "counted once".
- Unlinked complaints (no order) each count once and are placed at the newest position, which is the cautious choice.

Unchanged:
- The windows slide over all delivered orders and never reset.
- Categories are tracked separately.
- Shipping delays, wrong items and "other" never pause.
- "Significant increase" means at least 2 events in the latest 20 delivered orders at 2× or more the earlier rate **(proposed)**.
- Nothing happens automatically after a pause. Only you resume (reason of at least 20 characters). Complaints you have already reviewed don't re-trigger.

## 3. Supplier research and source verification (`app/suppliers/evidence.py`)

An assessment can **only** be built from sourced findings. Each finding stores:
- the source URL
- the date accessed
- the **exact quoted evidence**
- scope: product, supplier or platform-general
- status: verified, inferred or unavailable

Every finding is kept, and the latest one per item is used.

| Rule | How it is enforced |
|---|---|
| AI summaries are never primary evidence | Source types `ai_summary`, `ai_generated` and `llm` are refused |
| Never invent | Verified numbers must appear in the quote. A URL and a non-future access date are required. Placeholders and repeat-only quotes are refused |
| Inferred is not verified | Shown as LIMITED and never counts |
| Unverifiable required item | Recorded as unavailable (where searched) → NONE → INSUFFICIENT unless you approve an exception |
| Your spot-checks | On the product page, mark findings Passed or Failed after opening the source. The first product needs 3 passes. A failure (with what the source really shows) invalidates the finding, makes the supplier INSUFFICIENT and pauses sales if the product was selling or testing |
| Flags | Shown on the product and approval pages: product orders above store total, more reviews than orders, reviews analysed above reviews, ratings or percentages out of range, a review older than the listing, non-https or non-CJ sources for CJ items, sources older than 180 days, one URL backing many items, required items not verified. Flags are hints. Passing every check doesn't make a source truthful |

**When CJ's official policy counts (your decision).** All four of these must be verified by the code:
1. **CJ's role for this product:** a `fulfillment_role` finding of `cj_seller_fulfiller`, verified from an official https `cjdropshipping.com` listing, API or policy page. The roles are:
   - CJ as seller/fulfiller;
   - CJ as marketplace/intermediary;
   - third-party supplier using CJ fulfillment.
2. **It applies to this product and transaction:** the policy is recorded with scope `product` and a note (at least 30 characters) saying why.
3. **It is current and official:** read from an official CJ host **during this assessment** (same day, your decision). If the page can't be opened, it's recorded as *unavailable* with the reason, and the item doesn't count.
4. **Exact policy and source recorded:** a quote of at least 40 characters, plus the URL.

When all four hold, it counts as VERIFIED and no exception is needed. Otherwise it is LIMITED, with the reason shown (for example "third-party supplier using CJ fulfillment: CJ's policy is not the supplier's policy"). A CJ policy recorded as the *supplier's* is refused.

**Required items:**
- supplier rating
- supplier store-wide total orders
- **orders of this product (at least 30)**
- refund policy
- return policy
- dispute policy

**Where-available items:**
- product review count (at least 10)
- latest review date
- reviews analysed and the quality-negative count
- response rate
- on-time fulfillment

**Context items:**
- fulfillment role
- reviews with a purchase indicator
- listing date (listing age only)

**What the CJ API provides:**
- Verified: listing date (as listing age), review count, latest review date and reviews analysed.
- Inferred: the keyword-based negative count.
- Recorded as **unavailable**: orders of this product. The read-only endpoints used here don't return it.

So CJ-researched products start **INSUFFICIENT** until someone documents product orders, policies, rating and so on from a source.

**Not built:** an AI agent that browses supplier pages. It would now run through the budgeted Claude client (section 8), but it doesn't exist yet and needs your decision.

## 4. Initial creative research and hypothesis generation (`app/organic/creative.py`)

**Before the first video**, the content system must submit:

**1. A research brief** of sourced observations in four sections.
- **Competitor content:** same and similar product videos, top category content, hook, story and visual patterns, engagement, recurring questions.
- **Customer language:** competitor comments, reviews (including negative reviews), pre-purchase questions, complaints about alternatives, problems people want solved, reasons they hesitate.
- **Use cases:** problems solved, unexpected but legitimate uses, functional demonstrations, accurate before/after scenarios, emotional motivations.
- **Positioning:** what competitors promise, what they fail to say, our differentiator, customer segments, objections and honest answers.

**How observations are collected (your decision).** Each competitor or customer observation records:
- the platform
- the source URL
- the date accessed
- the comment or question, or a short paraphrase
- the product or category it is about
- the **collection method**

The allowed methods, in priority order:
1. `official_api`: official platform APIs and approved integrations;
2. `licensed_tool`: a licensed tool whose terms permit this collection and use (the tool must be named);
3. `manual_permitted`: an AI operator reading public pages where the platform's terms allow it.

Anything that looks like scraping, crawling, headless or automated browsing, bots, bypassing access, proxy rotation or captcha solving is **refused**.

- **Competitor comments are not required.** If they can't be accessed legitimately, the brief uses product or retailer reviews, forum posts, search trends, listing questions or YouTube comments where permitted.
- The brief must **disclose every missing source with the reason**. With no competitor comments, a `competitor_comment` disclosure is required.
- Disclosures are stored with the brief and shown on the organic test page and in the API.
- *Limitation:* the code checks what is declared. It cannot prove how a page was read. A false declaration would be a terms violation (Level 3, prohibited).

Brief rules:
- Competitor and customer observations need a URL and access date.
- Analysis items must cite the research items they are derived from.
- AI summaries are refused as sources.
- Minimums **(proposed)**:
  - at least 3 items per section;
  - at least 3 distinct competitor sources;
  - at least 1 negative review or complaint about an alternative;
  - at least 1 objection.

**2. A strategy** of at least 4 **(proposed)** distinct angles.
- Possible angles: problem→solution, common frustration, unexpected use case, educational demo, comparison, everyday situation, curiosity, objection handling, before/after, story.
- Each is a hypothesis with: key, angle, hook idea, the hypothesis itself, audience, emotion, call to action, and the research items it is based on.
- New research makes the old strategy stale; a new strategy is needed.

**Every video** must name:
- the strategy hypothesis it tests (and its angle must match)
- why the hook should work (at least 20 characters)
- target audience
- intended emotion
- call to action

**Originality:** a hook 80% or more similar to a competitor hook recorded in the research is refused **(proposed threshold)**. Competitor videos are studied for patterns only, never copied.

**After publishing:**
- Each video is marked supported, not supported or inconclusive, with a note comparing the numbers to the hypothesis.
- **Below 30 genuine visits (proposed), only "inconclusive" is allowed.**
- The learning report (`GET /api/content/learning`) aggregates results by angle, audience, emotion and hypothesis **across all products and tests**. It ranks by purchases, then checkouts, then add-to-carts, then genuine visits, never by views. It labels small numbers as weak evidence.

## 5. Content access permissions (`/api/content`, acting as `agent:content`)

Authentication uses a token you generate. Only its SHA-256 hash is stored, in `CONTENT_API_TOKEN_HASH`. Every rejected token is audited. All endpoints return 423 while the system is off.

**It CAN:**
- read the active organic test: product name, description, category, deadline, progress, hooks already used, content rules, creative readiness;
- submit the research brief and the strategy (validated as above);
- log videos (all provenance and hypothesis rules enforced) and get UTM tracking links;
- report cumulative metrics, with a source note;
- read performance for each video and angle, and mark results against hypotheses;
- read the cross-product learning report (creative data only);
- report usage of credits **already purchased**.

**It CANNOT:**
- approve anything, start, extend or stop a test, or confirm RED;
- create or edit products, prices, suppliers, supplier evidence or the store;
- see the ledger, budget, approvals, audit log, customer data, complaints or supplier data;
- spend money or request purchases;
- publish to social platforms (that happens in your own system);
- do anything while the system is off.

## 6. Spending and approval restrictions (`app/permissions.py`, `app/ledger.py`, `app/testing/rules.py`)

**Capital:**
- $500 hard cap. Exceeding it is **prohibited**: no approval can unlock it.
- $100 emergency reserve stays untouched. Only refunds may use it.
- Revenue and pending payouts are never counted as available money.
- Simulated entries never count.

**Ads:**
- $150 maximum total for experimental ads, counting pending requests.
- $50 maximum per product.
- Stop at $30 spent with no purchase.
- CPA is judged against break-even CPA after spending 1.5× the target CPA.
- Scaling needs at least 5 verified orders.
- The test plan is frozen before any money is spent.
- A paid test needs a GREEN organic result and an acceptable supplier (or your approved exception).

**Claude API:** $20 a month, **enforced in code** (section 8). It counts inside the $500 and can't touch the $100 reserve **(proposed: counted inside the $500)**.

**AI content tools:**
- $100 maximum inside the $500, counting pending requests.
- Every purchase is a `content.purchase` approval.
- You make the purchase yourself, then mark it bought on the Finance page.
- If reported usage exceeds approved purchases, a critical alert fires.

**Every Level-2 money action needs:** an amount, a reason, the expected benefit and the downside risk.

**Approvals:**
- Each approval can be used once.
- It is bound to the exact action, details and amount.
- Approving reserves the money; executing confirms it.

**Needs your approval (Level 2):**
- publish a product
- change a price or policy
- launch ads
- any spending
- order a sample or place a supplier order
- issue a refund
- make a customer commitment
- register an account
- extend an organic test
- approve a supplier exception
- buy content tools
- resume sales

**Automatic (Level 1):** research, calculations, reports, drafts, monitoring, flagging, **pausing sales** (protective, spends nothing), and Claude API calls, **only inside the enforced monthly limit**.

**Prohibited (Level 3), even with approval:**
- exceeding the budget
- unauthorized payments
- fake reviews or fake sales
- misleading claims
- getting around payment restrictions
- violating terms of service
- exposing credentials
- changing permissions

**Credentials:**
- environment or secret manager only; never in git, logs, docs or chat;
- the CJ client is read-only, with a 6-endpoint allowlist; it has no order or payment code;
- credentials are hidden from `repr` and `vars` and redacted from the audit log.

## 7. Traffic quality and PARKED rules (unchanged since the last review)

**Traffic:**
- More than 30% excluded traffic is a **warning** (flag, alert, investigate), never a rejection.
- While the investigation is open, the product can't be recommended RED.
- After it is resolved, the warning reopens only if the excluded share rises 5 or more points **(proposed)**.

**PARKED:**
- Every result names the likely issue (product, creative, traffic or store conversion) and a next step that needs your approval.
- Only "product", after the one extension and a full posting plan, can produce a RED *recommendation*, which you must confirm.
- Fixable marketing or store problems are parked, never killed.
- No re-test, ads or spending without your approval.

## 8. Claude API spending limit (`app/ai/budget.py`, `app/ai/client.py`), enforced

"A setting that displays a limit but cannot enforce it is not a spending control." So the limit is enforced like this:

**Single path:** `BudgetedClaude` in `app/ai/client.py` is the only code that can reach the Anthropic API. A test fails if any other module imports the SDK or names the API host.

**Before each call** the maximum possible cost is reserved:
- input is estimated pessimistically, at about 2 characters per token (real text is about 4);
- every input token is priced at the cache-write rate;
- the full `max_tokens` is priced at the output rate (thinking tokens are output, bounded by `max_tokens`).

The call is **refused and never sent** if any of these is true:
- this month's settled spend plus in-flight reservations plus this reservation would pass **$20.00**;
- it would pass the available capital or touch the $100 reserve;
- an agent (not you) calls while the system is off;
- it uses a feature without a price in the table: unknown models, fast mode, server tools such as web search, images or documents, `max_tokens` above 16,000, or other options.

**Refusals** are recorded, alerted on and audited.

**After each call** the real cost is booked from the response's `usage` (input, output, cache-write and cache-read tokens):
- it goes into the ledger under `ai_api`, rounded up to the cent;
- if usage is missing, or the outcome is unknown (timeout, connection error), the **full reservation stays charged**;
- a request the API rejects (4xx) costs nothing;
- an overrun beyond the reservation is booked and alerted on.

**Retries:** SDK retries are off, so one reservation is exactly one request.

**The limit itself** is `min(AI_MONTHLY_LIMIT_CENTS, $20 code rule)`. Config can lower it; only a code change can raise it.

**Prices** (per million tokens, Anthropic list prices as of 2026-11-03):

| Model | Input | Output |
|---|---|---|
| Opus 5.5 | $4 | $20 |
| Sonnet 5.5 | $2 | $10 |
| Haiku 5.5 | $0.10 | $0.50 (higher above 100K-token prompts) |

**Months** are UTC calendar months.

**Visible** on Finance: limit, settled, in flight, remaining, calls, refusals and recent calls. Settings shows the enforced limit.

**Limits of the enforcement:**
- The check-and-reserve is atomic **within one server process**. Running several processes against one database would need a database-level lock first.
- **Second, independent limit (your decision, required):** calls are refused until you confirm one of these in Settings → Claude API second limit:
  - **Anthropic Console spend limit** of $20/month or less (Console → Settings → Limits), if your account lets you set that amount;
  - **prepaid credits** of $20 or less with **auto-reload OFF**, if the console won't take an exact $20 limit. The API then stops when the credits run out.

  The app can't read your console, so this records what you say you set. It doesn't verify it.

**Model tiers** (`TASK_MODELS` in `app/ai/client.py`): every call names a task, and the task picks the model:

| Task | Model |
|---|---|
| research organisation, content planning, scripts, reporting, analytics | Haiku 5.5 (cost-effective) |
| supplier-risk assessment, strategic analysis | Opus 5.5 |

An unknown task or a model override is refused. All tiers share the one $20 ceiling.

**Capital:** AI spend comes out of the $500 starting capital (confirmed), never the $100 refund reserve. Raising $20 needs your approval and a code change.
