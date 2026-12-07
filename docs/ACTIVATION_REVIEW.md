# Activation review (final, review version `2026-12-07b`)

The system is **OFF**. It does not activate itself, and nothing in this change activates it.

While it is off:
- the content API answers `423 Locked`;
- unattended CJ research refuses to run. You can still start a run yourself with `scripts/cj_research.py`.

The money and approval rules below apply **whether the system is on or off**.

**To activate:** go to Settings → System activation, tick all seven items, then press Activate. The audit log records it.

The activation is tied to the review version. If any of these rules change later, the version changes and the system **switches itself off** until you review again. It never switches itself on.

Values marked **(proposed)** are my estimates and need your confirmation. They also appear on the Settings page.

---

## 1. Supplier scoring and evidence rules (`app/suppliers/risk.py`)

**Outcomes (your definitions):**

| Outcome | Meaning | Can launch? |
|---|---|---|
| INSUFFICIENT | Required evidence is missing **or cannot be verified** | Only with your written exception |
| CONCERNING | Evidence exists but shows meaningful risk: a red flag, or more than 30 points | Only with your written exception |
| ACCEPTABLE | Evidence meets the minimum standards | Yes (organic test only) |

**The 30-point threshold and every weight are provisional and unvalidated.** The dashboard says this next to every score.

Every assessment shows each factor, its points, its evidence, and whether it is **risk** or **uncertainty**. It also shows both subtotals and the reason for the outcome, never just a number.

| Factor | Kind | Points |
|---|---|---|
| Rating below 4.0 | risk | 30, **red flag** |
| Rating 4.0–4.49 | risk | 10 |
| More than 10% of reviews mention damage, defects, poor materials or "not as described" | risk | 30, **red flag** |
| 5–10% of reviews mention those problems | risk | 15 |
| On-time fulfillment below 85% | risk | 25, **red flag** |
| On-time fulfillment 85–89% | risk | 15 |
| Response rate below 80% | risk | 10 |
| Fewer than 100 supplier orders | uncertainty | 10 |
| 100–999 supplier orders | uncertainty | 5 |
| Product listed less than 3 months | uncertainty | 5 |
| Fewer than 20 product reviews | uncertainty | 10 |
| Latest review older than 90 days | uncertainty | 10 |
| Latest review date unknown | uncertainty | 5 |
| A "where available" item explained as unavailable | uncertainty | 5 |

- A short history adds uncertainty but weighs less than a defect pattern. One month of history scores 5; a 12% defect share is a red flag.
- Review shares based on fewer than 20 reviews are labelled **SMALL SAMPLE, weak evidence**.

**Your example:** 800 orders, 2 months on this product, and 12 reviews, one of which mentions a quality problem.
- Score: 15 risk points (1 of 12 = 8%) + 20 uncertainty points = 35.
- Result: **CONCERNING**. It stays CONCERNING until the evidence improves or you approve an exception.
- Note that the risk points come from a *single* review, which is labelled as a small sample.

**Learning without loosening (`app/suppliers/calibration.py`, Suppliers page):**
- Each supplier score is compared with real outcomes: quality-complaint and refund rates on delivered orders.
- Outcomes only count once a product has at least 20 delivered orders.
- The report can **only suggest tightening**. For example: "scored ACCEPTABLE, but 20% of orders had quality complaints."
- Thresholds and weights are code constants. No agent, API, dashboard form or report can change them; a test checks this.

## 2. Ongoing quality monitoring (`app/customers/complaints.py`)

**Automatic PAUSE of new sales. Never automatic termination.**

| Trigger | Action |
|---|---|
| Any safety complaint | Immediate pause + CRITICAL alert |
| 2 quality complaints from **different orders** within any 20 consecutive delivered orders | Pause + alert |
| 3 quality complaints within any 30 consecutive delivered orders | Pause + alert |
| Significant increase in refunds, chargebacks or not-as-described complaints | **Investigation flag** + alert. Sales continue unless a pause rule triggers |

- The windows slide over **all** delivered orders and never reset after the first orders. (The old "first 10 orders" rule is covered by the 20-order rule.)
- Quality complaint categories, each tracked separately:
  - damage
  - defect
  - poor materials
  - not as described (misleading description)
  - appearance mismatch
  - function mismatch
  - other quality
- Shipping delays, wrong items and "other" are tracked but never pause sales.
- A quality complaint that isn't linked to an order is treated as the newest order. That is the cautious choice.
- **How the 30-order rule counts:** it counts complaints, so two different problems on the same order count twice. The 20-order rule counts distinct orders.
- **"Significant increase" (proposed):** at least 2 events in the latest 20 delivered orders, at 2× or more the earlier rate. Below 20 earlier orders, 2 events are enough. A flag stays open until you record what you found, and it reopens only if new events arrive.
- **Nothing happens automatically after a pause:** no resume, no supplier change, no refund, no spending.
  - You resume on the product page, or through a `store.resume_sales` approval, with a reason of at least 20 characters.
  - Complaints you have already reviewed don't trigger another pause. A new complaint that completes a window does.
- Refunds, chargebacks and complaints are recorded separately. Refunds and chargebacks also go into the ledger.

## 3. Supplier research and source verification (`app/suppliers/evidence.py`)

An assessment can **only** be built from sourced findings. Each finding stores:
- the source URL
- the date accessed
- the **exact evidence** quoted
- scope: product-specific, supplier-wide, or platform-general
- status: verified, inferred or unavailable

**The rules are checked by code, not by trust:**

| Rule | How it is enforced |
|---|---|
| AI summaries are never primary evidence | Source types `ai_summary`, `ai_generated` and `llm` are refused |
| A general CJ policy is never assumed to be this supplier's | Official CJ policies must be recorded as `platform_general`, which cannot satisfy refund, return or dispute requirements |
| Never invent information | A verified number must appear word-for-word in the quoted evidence. A verified finding needs an http(s) URL and a non-future access date |
| Inferred is not verified | Inferred findings are shown but never count. They need a note on what the inference is based on |
| Unverifiable required item = INSUFFICIENT | It is recorded as unavailable with where it was searched. The assessment stays INSUFFICIENT unless you approve a written exception |
| Latest finding per item wins | Older findings stay in the history |

**Required items:**
- supplier rating
- supplier total orders
- refund policy
- return policy
- dispute policy
- date the product was first listed

**Where-available items:**
- review count
- latest review date
- reviews analysed and the quality-negative count
- response rate
- on-time fulfillment

**Allowed sources:**
- CJ product listings
- CJ supplier profiles
- official CJ policies (platform-general only)
- the CJ API
- product reviews
- supplier reviews
- supplier communications
- other credible sources

**What the CJ API provides:** listing date, review count, latest review date and reviews analysed, all as verified findings. The keyword-based negative count is only **inferred**: someone must read the reviews and record a verified count.

The API does not provide rating, order history, policies, response rate or fulfillment history. So CJ products start as **INSUFFICIENT**.

**Not built yet:** an AI agent that browses supplier pages and records findings. It needs the Claude API, which costs money, so it needs your decision. Today findings come from the CJ API, from you through the dashboard, and from any future agent through the same validated functions.

## 4. Initial creative research and hypothesis generation (`app/organic/creative.py`)

**Before the first video**, the content system must submit:

**1. A research brief** of sourced observations in four sections.
- **Competitor content:** same and similar product videos, top category content, hook, story and visual patterns, engagement, recurring questions.
- **Customer language:** competitor comments, reviews (including negative reviews), pre-purchase questions, complaints about alternatives, problems people want solved, reasons they hesitate.
- **Use cases:** problems solved, unexpected but legitimate uses, functional demonstrations, accurate before/after scenarios, emotional motivations.
- **Positioning:** what competitors promise, what they fail to say, our differentiator, customer segments, objections and honest answers.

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

**Automatic (Level 1):** research, calculations, reports, drafts, monitoring, flagging, and **pausing sales**. Pausing is protective and spends nothing.

**Prohibited (Level 3), even with approval:**
- exceeding the budget
- unauthorized payments
- fake reviews or fake sales
- misleading claims
- getting around payment restrictions
- violating terms of service
- exposing credentials
- changing permissions

**Not enforced yet:** the AI API monthly limit (`AI_MONTHLY_LIMIT_CENTS`, $20) is only a setting, because no Claude-API agent runs yet. It must be enforced before one does.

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
