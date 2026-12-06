# Architecture

## Shape
One Python service (FastAPI) + one database. The dashboard is server-rendered by the same
service (Jinja templates, no JS build). Agents are Python classes that run inside the
service or as scheduled jobs; they never call external systems except through the gate.

```
            Owner (phone / laptop)
                    │  HTTPS, password + signed session cookie
            ┌───────▼────────────────────────────────────────┐
            │ FastAPI                                         │
            │  Dashboard (Jinja)     JSON API (/api)          │
            │          │                     │                │
            │   ┌──────▼─────────────────────▼──────┐         │
            │   │  PERMISSION GATE (code, not DB)   │◄── every agent action
            │   │  L1 allow · L2 approval · L3 block│         │
            │   └──────┬───────────────┬────────────┘         │
            │          │               │                      │
            │   Approval queue    Budget ledger (cents)       │
            │                                                 │
            │  Agents: CEO · Research · Supplier · Competitor │
            │          Store · Marketing · Orders · Support   │
            │          Finance                                │
            │          │                                      │
            │  Integrations (adapters, swappable):            │
            │   Claude API · CJ · Shopify · Meta · TikTok     │
            └──────────┼──────────────────────────────────────┘
                       ▼
                SQLite (→ Postgres later) + daily backups
```

## Key decisions (plain English)
| Decision | Why |
|---|---|
| Dashboard server-rendered in FastAPI instead of a separate Next.js app | One thing to deploy, secure and pay for. Next.js can be added later if the UI outgrows it; nothing in the backend depends on it. |
| SQLite first, Postgres-ready via SQLAlchemy + Alembic | Free, zero-ops, a file you can back up. Switching is a `DATABASE_URL` change + migration. |
| No Celery/Redis | A daily routine of a few dozen jobs doesn't need a queue cluster. Stage 6 uses APScheduler/cron in-process. |
| Permission map hardcoded and immutable | An agent cannot grant itself permissions, because permissions aren't data it can write. |
| Approvals bound to a hash of action+payload+amount, single-use | Approving "$50 ads for campaign A" cannot be reused for $90 or campaign B, or executed twice (duplicate-order protection). |
| Money reserved at approval time and re-checked | Two approvals can't jointly exceed the cap. |
| Revenue never counted as available capital | Only paid-out cash, net of refunds/fees, is spendable. |
| Profit is calculated, never AI-estimated | The AI supplies evidence and judgement; margins come from arithmetic on supplier costs. |
| Evidence-weighted scoring with a confidence number | A product with no evidence can't be labelled a candidate, however good the story. Simulated evidence earns zero confidence. |

## Data sources — what is actually available (verified Dec 2026, re-check before building)
This is the biggest constraint on "autonomous research". Several popular sources have **no
official API for what dropshippers want**:

| Source | Official access | Reality |
|---|---|---|
| CJdropshipping | Free API with account (product list, variants, inventory per warehouse incl. US, freight calculation, orders) | **Best structured source.** Daily API point limits apply. |
| Meta Ad Library | API covers political/social-issue ads, plus ads delivered to EU/UK | **US-only commercial ads are not in the API.** Website search is manual. Spend/reach not disclosed for commercial ads. |
| TikTok Creative Center / trends | No general public API | Manual review, or TikTok Research API (academic, not for commerce). |
| Google Trends | Limited-access API (alpha); no general public API | Manual or apply for access. |
| Amazon Best Sellers | Requires Amazon Associates / product API with qualifying sales | Not available to us at day 1. |
| Reddit | API with commercial-use terms | Needs approval for commercial use. |
| Claude API web search tool | Paid per search | Legitimate way for agents to read public pages; costs controlled by the AI monthly limit. |

**Consequence:** the research engine is designed as *CJ data (costs, shipping, stock) + Claude
web research + owner-entered evidence*, all scored by the same engine. Unauthorized scraping is
not used.

## Roadmap
| Stage | Content | Status |
|---|---|---|
| 1 Foundation | DB, migrations, permission gate, approval queue, budget ledger, audit log, agent framework, unit economics, scoring engine, owner auth, dashboard shell, backups, tests | **done** |
| 2 Product intelligence | CJ adapter (catalog, freight, US stock), Claude research agent with cost cap, supplier comparison (≥3), competitor reports, daily top-10 shortlist | next |
| 3 Structure & store | Business-structure decision (you), Shopify adapter in dev store, listing generator, pricing | needs your decisions |
| 4 Marketing | Creative briefs, hooks/scripts, test plans with max CPA from break-even math | |
| 5 Operations | Orders, idempotent supplier ordering, tracking, support drafts, real finance sync | |
| 6 Orchestration | Scheduler (morning/day/evening), CEO reasoning, automated reports | |
| 7 Validation | Failure recovery, security review, end-to-end on sandbox; launch only after your approval | |
