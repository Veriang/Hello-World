# Organic validation (owner rules 2026-12-06, revised)

A paid test plan can only be created for a product with a GREEN organic result. GREEN only makes
a product eligible for a **proposed** paid test; the plan and its budget still need owner approval.

## Statuses
| Status | Meaning |
|---|---|
| **YELLOW** | Inside the initial 14 days or the approved 7-day extension |
| **EXTENSION REVIEW** | Day 14, not green. The system recommends the extension with a documented reason; **owner approves or rejects** it in the approval queue. Rejecting → PARKED |
| **GREEN** | ≥ 1 verified purchase OR ≥ 5 genuine started checkouts (any time) |
| **RED RECOMMENDED** | After the extension, diagnosis = bad product. **Owner must confirm** (with a note) or overrule → PARKED |
| **RED** | Owner confirmed |
| **PARKED** | Not fairly judged. History kept; no ads, no re-test by AI, no spending without owner approval |

## The diagnosis: bad product vs bad marketing vs not enough exposure
Evaluated on the whole funnel, not a single visit count:
1. **Suspicious traffic** (owner 2026-12-07): more than 30% of sessions excluded is a **warning only**. The test is
   flagged, you are notified and an investigation note is needed. Invalid traffic is already excluded. The product
   is never rejected for this alone; only an *open* investigation prevents a RED.
2. **Not enough exposure**: fewer than 250 genuine unique visitors. Also flags views-without-clicks
   (hook/CTA problem) and clicks-without-visits (link, speed or tracking problem).
3. **Marketing/store problem**: interest exists (≥3 add-to-carts, ≥2 checkouts or ≥1 purchase) but
   doesn't convert (price, shipping cost, trust, checkout friction), OR the product page hasn't passed
   the quality review.
4. **Bad product**: ≥ 250 genuine visitors, page review passed, posting plan completed, and no
   meaningful buying intent. This is the only route to a RED recommendation.

Every diagnosis also names the **likely issue**: product / creative / traffic / store conversion, plus a
suggested next step that needs your approval. Fixable marketing or store problems are PARKED, never killed.
See docs/ACTIVATION_REVIEW.md §4.

## Traffic quality
Sessions are recorded as raw, bot, duplicate and internal; **genuine = raw − excluded**. Only genuine
visitors, add-to-carts and checkouts count. Purchases count only after the verified-purchase filter.

## Product page quality review (required before any RED)
Real product images matching the supplier footage · price, total shipping cost and delivery time
shown before checkout · return policy linked · no unverifiable claims · fast on a phone ·
checkout tested end to end.
