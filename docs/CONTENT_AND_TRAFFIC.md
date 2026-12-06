# AI content production & traffic to the store

## Capacity (owner 2026-12-06)
- ONE active product at a time (enforced) until the production + publishing pipeline is proven.
- 2 original videos/day per active product → 14/week → 28 in the initial test.
- The system may later recommend more active products based on production capacity, content quality,
  generation cost, publishing limits and analytics capacity. That's a recommendation; you decide.
- Quality over volume: missing the posting target makes a RED impossible (the test wasn't run as
  planned), but it is never a reason to publish weak content.

## Content provenance rules (enforced on every logged video)
| Rule | Why |
|---|---|
| Media source must be recorded: supplier footage, licensed stock, AI-generated, or mixed | Audit trail |
| Licence/permission reference is mandatory | Copyright. Supplier footage needs the supplier's permission for reseller use |
| **AI-generated footage may not show the product or what it does**; demonstrations must use real supplier footage | An AI video of a product we've never seen could show performance it doesn't have. That would be a misleading claim (Level 3 prohibited) and drives refunds |
| AI-generated or mixed content must carry the platform's AI label | TikTok, Meta and YouTube require labelling realistic AI content (verify current policy before launch) |
| Same hook + same angle = repeat, not counted | Keeps the 28 genuinely different |

AI is used for hooks, scripts, voiceover, captions, text overlays, scene/b-roll that doesn't depict
the product, and editing supplier footage.

## Traffic to Shopify product pages
1. Product page link in each profile bio (`utm_content=bio`).
2. A clear call to action in every video and caption.
3. Platform-supported product links / shopping features where available.
4. TikTok Shop: evaluated as a separate channel later, never the only one. *(Requirements to be verified before any account is opened.)*
5. Instagram/Facebook shopping: to be investigated. *(Not yet verified.)*
6. Every link is UTM-tagged: `utm_source=<platform>&utm_medium=organic&utm_campaign=organic-<test>&utm_content=<creative code>`.

Tracked per platform **and** per creative: views, link clicks, raw/bot/duplicate/internal sessions,
genuine visitors, add-to-carts, started checkouts, verified purchases, engagement, saves.
Views are never treated as store traffic.

## Connecting your AI content system (`/api/content`)
Create a token with `python scripts/make_content_token.py`, put the **hash** in `.env`
(`CONTENT_API_TOKEN_HASH`) and give the **token** to your system (`Authorization: Bearer <token>`).

Scope: acts as `agent:content`. It cannot approve, extend, start tests, change products,
see finances or spend money. Every rejected login is audited.

| Endpoint | Purpose |
|---|---|
| `GET /api/content/active` | Active organic test: product, deadline, progress, hooks/angles already used, content rules |
| `POST /api/content/organic/{id}/posts` | Log a produced video (hook, angle, platforms, media_source, license_ref, depicts_product, ai_label_applied, optional product_url). Returns creative code + UTM links per platform. Breaking a provenance rule → 422 with the reason |
| `POST /api/content/organic/{id}/metrics` | Cumulative metrics per platform/creative with source note |

Recommended loop for your system: read `/active` → generate a video with an unused hook/angle →
log it → publish with the returned tracking link → report metrics daily.

## No physical inspection → supplier evidence first
The owner decided products are never inspected. To make up for that, an organic test can only
start when real (not simulated) evidence exists for **supplier reliability** and **refund risk**
(e.g. supplier rating and order history, review analysis of damage/"not as described" complaints).
*(Claude's proposal; awaiting confirmation.)*
