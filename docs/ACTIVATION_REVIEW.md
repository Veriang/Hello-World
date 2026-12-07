# Activation review: read before switching the system on

The system ships **inactive**. While inactive:
- the content API answers `423 Locked` to every authenticated call;
- unattended CJ research refuses to run (an owner-started run with `scripts/cj_research.py` still works).

The money and approval rules apply whether the system is active or not.

To activate, go to **Settings → System activation**. Tick each of the six items below, then press **Activate**. The system refuses activation if any item is unticked. Activation and deactivation are recorded in the audit log.

Values marked *(proposed)* are Claude's proposals. They are in effect but await your confirmation, and they are listed on the Settings page.

---

## 1. Supplier approval rules (`app/suppliers/risk.py`)

Supplier risk scoring replaces physical inspection. It lowers risk but guarantees nothing.

**Required evidence.** If any of these is missing, the outcome is **INSUFFICIENT**:
- supplier rating
- total order history
- refund policy
- return policy
- dispute policy
- months spent selling this specific product
- at least one source (URL, API or screenshot)

**Evidence where available.** Provide each item, or state why it is unavailable. An unavailable item costs 5 points and does not block. Silence blocks.
- product review count and date of the latest review
- reviews analysed, and how many mention damage, poor materials, defects or "not as described"
- supplier response rate
- on-time fulfillment history

**Risk points.** 0 means no identified risk.

| Factor | Points |
|---|---|
| rating 4.0–4.49 | +10 |
| rating below 4.0 | RED FLAG |
| fewer than 100 orders | +15 |
| 100–999 orders | +5 |
| fewer than 20 reviews | +10 |
| latest review older than 90 days | +10 |
| date of latest review unknown | +5 |
| negative-quality share above 5% | +15 |
| negative-quality share above 10% | RED FLAG |
| response rate below 80% | +10 |
| on-time fulfillment 85–89% | +15 |
| on-time fulfillment below 85% | RED FLAG |
| fewer than 3 months selling this product | +10 |
| "where available" item explained as unavailable | +5 |

**Outcomes:**
- **ACCEPTABLE:** nothing missing, no red flag, and 30 points or fewer *(threshold proposed)*.
- **CONCERNING:** a red flag, or more than 30 points.
- **INSUFFICIENT:** something required is missing.

An organic test cannot start unless the latest assessment is ACCEPTABLE, or you approve an exception. Exceptions go through the approval queue, need a written justification of at least 30 characters, and are single-use per assessment.

**What CJ can and cannot tell us.** The CJ API supplies:
- product cost
- US stock
- US→US shipping price and time
- product reviews
- how long the product has been listed

It does **not** supply supplier rating, order history, refund, return or dispute policies, response rate or fulfillment history. So every CJ-researched product starts as **INSUFFICIENT** until a person or the research agent records that evidence with sources.

Negative-review detection on CJ reviews uses keyword matching in English and Spanish. It is labelled as such and needs checking.

## 2. Complaint pause rules (`app/customers/complaints.py`)

- **Quality complaint categories:** damage, defect, not as described, poor materials, appearance mismatch, function mismatch.
- **Other categories** (tracked, never trigger a pause): shipping delay, wrong item, other.

**Pause triggers:**
- **Two or more different orders** with a quality complaint, within the **first 10 delivered** (non-test) orders, pause new sales automatically and send a WARNING. Two complaints on the same order count once.
- **Any safety complaint** pauses immediately and sends a CRITICAL alert. Safety overrides an existing quality pause.

**Never automatic:** resuming sales, changing supplier, refunds and any spending. Only the owner can resume, either on the product page or through a `store.resume_sales` approval, with a reason of at least 20 characters. Complaints already acknowledged at resume don't re-trigger the pause. A new qualifying complaint does.

Refunds, chargebacks and complaints are recorded separately. Refunds and chargebacks also go into the ledger.

*Open question:* after the first 10 delivered orders, the quality rule stops applying. Should a rolling window continue it (for example, 3 or more of any 20 consecutive orders)?

## 3. Traffic-quality rules (`app/organic/`)

- Genuine visitors = raw sessions − (bot + duplicate + internal). Only genuine traffic counts.
- More than **30% excluded** is a **warning threshold only**. It:
  - flags the test and sends a notification;
  - needs an investigation note of at least 20 characters to resolve;
  - is never a rejection by itself.
- While the investigation is open, the test can't be recommended RED; the most it can do is park.
- Once resolved, the warning is raised again only if the excluded share rises by **5 points or more** above the level you investigated *(proposed)*.

## 4. PARKED decision logic (`app/organic/evaluate.py`)

After the posting period, every result has a diagnosis and a **likely issue**:

| Diagnosis | Likely issue | Suggested next step (needs your approval) |
|---|---|---|
| Under 250 genuine visitors, click rate below 0.5% | **creative** | new hooks and angles aimed at clicks |
| Under 250 genuine visitors, otherwise | **traffic** | more reach, or fix the link or tracking if clicks don't arrive |
| Buying interest (3 ATC / 2 checkouts / 1 purchase) but no conversion | **store conversion** | fix checkout, price or shipping presentation |
| Product page review not passed | **store conversion** | complete the page review |
| Traffic investigation still open | **traffic** | finish the investigation |
| 250 or more genuine visitors, reviewed page, full posting plan, no meaningful intent | **product** | owner decides whether to confirm RED |

After day 14 you decide on the one 7-day extension. After the extension, only the **product** diagnosis can produce a *RED recommendation*, which you must confirm. Everything else is **PARKED**, with full history kept.

A parked product gets no automatic re-test, no ads and no spending. Any further test needs your approval.

## 5. Content-generation budget controls (`app/content_budget.py`)

- **$100 maximum** for AI video tools, inside the $500. It is a ceiling, not permission.
- Every credit pack or subscription is a `content.purchase` approval request. Each request needs a reason, an expected benefit and a downside risk. The cap counts both approved and *pending* requests.
- Approving a request reserves the money (it is then "committed"). You make the purchase yourself, then click **Mark bought** on the Finance page. Cancelling releases the money.
- The content system reports usage with `POST /api/content/usage`. That endpoint cannot buy anything. If reported usage exceeds approved purchases, a CRITICAL alert fires.
- The Finance page shows:
  - cost per generated video
  - cost per published original creative
  - approved, bought and remaining amounts

## 6. Content API: what it can and cannot access

Authentication uses a token you generate. Only its SHA-256 hash is stored, in `CONTENT_API_TOKEN_HASH`. The API acts as `agent:content`.

**It CAN:**
- read the active organic test: product name, description, category, deadline, progress, hooks and angles already used, and the content rules;
- log a produced video. Provenance rules are enforced:
  - a licence reference is required;
  - AI footage can't depict the product;
  - supplier footage must be marked as checked for accuracy;
  - AI-generated content needs the AI label;
  - repeat hooks don't count.
- get UTM tracking links per creative and platform;
- report cumulative metrics, with a mandatory source note;
- read creative performance, ranked by purchases, then checkouts, then add-to-carts, then genuine visits (never by views);
- report usage of credits that were **already purchased**.

**It CANNOT:**
- approve anything, extend a test, start or stop a test, or confirm RED
- create or edit products, prices, suppliers or the store
- see the ledger, the budget, approvals, the audit log or customer data
- spend money or request purchases
- publish to social platforms on your behalf; publishing happens in your own system
- work at all while the system is inactive (423)

Every rejected token is audited.

---

## Credentials

- **CJ:** `CJ_ACCESS_TOKEN` (preferred) or `CJ_API_KEY`.
  - Environment or secret manager only. Never in git, logs, docs or chat.
  - The client allowlists 6 read-only endpoints.
  - Order, payment and "add to my products" calls are refused before any request leaves the machine.
  - Credentials are hidden from `repr` and `vars`, and are redacted from the audit log.
- **Content API token:** only its hash is stored.
