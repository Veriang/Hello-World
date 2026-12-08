# External accounts & API keys

Nothing here is registered by the system. Each account creation is an approval item.

| Account / key | Needed for | Stage | Cost | Who must open it | Env var |
|---|---|---|---|---|---|
| Anthropic API key | All AI agents | 2 | pay per use, $20/mo enforced in code + **required** Anthropic-side limit (console ≤$20, or prepaid ≤$20 with auto-reload off), recorded in Settings before any call | you | `ANTHROPIC_API_KEY` |
| CJdropshipping account + API key | Supplier costs, shipping, US stock | 2 | free | business owner (wife) or you as operator | `CJ_ACCESS_TOKEN` (preferred) or `CJ_API_KEY` |
| IRS EIN | Payments, bank, supplier tax forms | 3 | free | wife | — |
| Business bank account | Payouts, supplier/ad payments | 3 | $0 target | wife | — |
| Shopify store (start as dev/trial) | Storefront | 3 | see BUDGET | wife as owner, you as staff | `SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ADMIN_TOKEN` (custom app, least scopes) |
| Shopify Payments / PayPal Business | Checkout | 3 | % fees | wife | — |
| Domain registrar | Store domain | 3 | ~$15/yr | either | — |
| Meta Business + Ad account | Ads (+ Ad Library manual research) | 4 | ad spend | either | `META_ACCESS_TOKEN` |
| TikTok Business / Ads | Ads, organic | 4 | ad spend | either | `TIKTOK_ACCESS_TOKEN` |
| Content API token (self-generated) | Your external AI content system | now | free | you | `CONTENT_API_TOKEN_HASH` (hash only) |
| Business email (domain) | Support | 5 | $0–6/mo | either | — |

Security rules: keys only in `.env` / the host's secret manager, never in git, never shown in the
dashboard (Settings shows only configured / not configured). Use separate least-privilege keys.

**CJ specifically:** the client is read-only (6 allowlisted endpoints: auth, product search, variants, inventory,
reviews, freight quote). It has no order or payment code, and refuses those paths. It holds the token without
exposing it in repr/vars/errors, and the audit log redacts anything credential-shaped. Prefer providing a
`CJ_ACCESS_TOKEN` (expires after 180 days) over the long-lived API key. Never pass credentials as
command-line arguments.
