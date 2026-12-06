# Organic validation (owner rules 2026-12-06)

Required before any paid test: `create_plan` refuses a product without a GREEN organic result.
GREEN only makes a product **eligible** for a paid test plan. The plan (break-even CPA, target CPA,
margin, max budget, stop conditions) still has to be created and approved by you.

## Process
- 14 days, 28 original pieces of content (2/day), short-form video on TikTok, Reels and Shorts.
- One video cross-posted to all three platforms counts as **one** original piece.
- Same hook + same angle again counts as a **repeat** and doesn't count toward the 28.
- Several products can run at the same time; each has its own test, posts and targets.
- Only a product that already passes the economic kill rules can start an organic test,
  so no content is made for products that can't make money.

## Decisions
| Result | Condition |
|---|---|
| **GREEN** | ≥ 1 verified purchase OR ≥ 5 genuine started checkouts (can happen before day 14) |
| **YELLOW** | Day 14, not green, and: traffic < adequate, OR meaningful interest, OR fewer than 28 original posts published |
| **RED** | Day 14, adequate traffic, no meaningful interest, plan followed. Or: extension over, adequate traffic, still not green |
| **PARKED** *(added)* | Extension over, not green, traffic **still** below adequate. Not proven bad, not eligible for ads, no further AI extension. Owner decides |

Proposed definitions (Claude's proposals, awaiting confirmation; see Settings):
- **Adequate traffic** = 250 genuine organic product-page visits. At a 1% conversion rate, 250 visits
  with zero purchases happens by chance only ~8% of the time, so zero purchases at 250 visits is a real signal.
- **Meaningful interest** = ≥ 3 add-to-carts or ≥ 2 started checkouts.

## Extension
- Only from YELLOW, maximum once, 7 days / up to 14 more posts.
- A documented reason (30+ characters) is mandatory and stored in the audit log with who extended it.

## Safeguards
- Views, likes, engagement, saves and CTR are tracked and shown, and never decide anything.
- Metrics are cumulative per platform, can't go down, and must state their source.
- Verified purchases exclude test orders, cancelled, unpaid, high fraud risk, non-organic source,
  and the same customer + items within 24h (`verified_organic_purchases`, used once Shopify is connected).
- Organic traffic is separated by UTM tags: `utm_source=tiktok|instagram|youtube&utm_medium=organic`.
