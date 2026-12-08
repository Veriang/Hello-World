# $500 budget and operating costs

Prices are estimates as of Dec 2026 — each one is confirmed and goes through the approval queue
before any money moves.

## Monthly operating costs
| Item | Essential? | Est. monthly | Note |
|---|---|---|---|
| Run the dashboard on your own computer | essential (phase 1) | $0 | Good enough until orders exist |
| Small VPS for 24/7 agents | optional until launch | $5–7 | Only once the daily routine must run unattended |
| Claude API | essential | ≤ $20 (enforced, all models combined) | Paid from the $500, never the $100 reserve (owner-confirmed). Second limit at Anthropic required before any call (console limit or ≤$20 prepaid, auto-reload off). Enforced in code: each call reserves its maximum cost first and is refused past $20/month, the capital or the reserve (`app/ai/budget.py`). Config can only lower it. Booked in the ledger (`ai_api`) |
| CJdropshipping account + API | essential | $0 | |
| Shopify Basic | essential at launch only | ~$29–39 | Not before a product is validated; watch for trial promos |
| Domain | essential at launch | ~$1–2 ($12–20/yr) | |
| Shopify apps | optional | $0 | Avoid paid apps at start |
| Ads | variable | per test plan | Never without approval |
| **Before launch** | | **~$10–20** | |
| **After launch (excl. ads)** | | **~$45–65** | |

## Allocation of the $500 (updated to owner capital rules, 2026-12-06)
| Bucket | Amount | Why | Expected benefit | Downside risk |
|---|---|---|---|---|
| AI research (2 months) | $30 | Claude API for research + reports | Evidence-backed shortlist before any store cost | Small; hard-capped |
| Product samples | $60 | 1–2 units of top candidates from US warehouses | Check quality and real delivery time; film our own organic videos | Product disappoints, which is cheap to learn |
| Shopify (first 1–2 months) | $45 | Only after a product passes organic validation | Needed to sell | Fixed cost if tests fail |
| Domain | $15 | Trust | Better conversion than a myshopify URL | Small |
| Experimental ads (hard cap) | **$150** | Max 3 tests × $50 | Real purchase data under frozen kill rules | Can be lost entirely |
| Emergency reserve (protected) | **$100** | Refunds, chargebacks, supplier failures | Keeps us solvent | Locked by the system; refunds only |
| Unallocated | $100 | Not needed yet | Flexibility | Each use needs your approval |
| **Total** | **$500** | | | |

Not included: LLC formation (deferred) and the CPA consult (separate decision).
See `KILL_RULES.md` for how each limit is enforced.
