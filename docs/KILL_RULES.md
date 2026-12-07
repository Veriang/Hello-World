# Owner kill, scaling and capital rules

Source of truth: `app/testing/rules.py` (version `owner-2026-12-06`). Enforced in backend code;
covered by `tests/test_kill_rules.py`. Each test stores the rules version it ran under and a
fingerprint of its plan; a plan changed after approval cannot be evaluated.

## How each rule is enforced
| Owner rule | Enforcement |
|---|---|
| Max $50 test budget per product | Plan builder refuses budgets > $50 |
| Stop at $30 spent with no purchase | Automatic kill when results are entered. Uses the **stricter** of $30 and 1.5× target CPA |
| …unless strong evidence + explicit approval | Owner-only exception, once per test, written evidence required (40+ chars), cannot exceed the original budget |
| Stop if CPA > break-even after 1.5× target CPA spent | Automatic kill (see interpretation note below) |
| Never increase spend because of clicks/engagement | The evaluator has no inputs for clicks, CTR, likes or add-to-carts, so they can't affect it. Only verified purchases count |
| Product kill: margin < 25% before ads | Knockout in scoring + plan refused |
| Product kill: break-even CPA too low | Knockout if break-even CPA < **$15** *(confirmed by owner 2026-12-06)* |
| Product kill: no reliable supplier / slow shipping | Plan refused if shipping time unknown or > **15 days** *(proposal — confirm)* |
| Product kill: quality/safety/legal/IP concerns | Risk flags and prohibited categories → knockout |
| Scale only with ≥5 verified orders, positive contribution after ads, reliable fulfillment, acceptable refunds/complaints, repeatable results | `scale_blockers()`; reaching the budget with ≥5 profitable orders only opens a **scale review**, never automatic scaling. Thresholds: refunds ≤ 5%, complaints ≤ 5%, orders on ≥ 3 distinct days *(proposals — confirm)* |
| Max $150 total experimental ads | Gate refuses any ad request that would push reserved + spent + pending ad money over $150 |
| Keep ≥ $100 emergency reserve | Gate refuses any spend that leaves available capital below $100 (refunds are exempt; that's what the reserve is for) |
| Never exceed $500 without approval | Budget cap; only the owner can change it, and the change is logged in the audit trail |
| Mandatory test plan | No ad budget can be requested without a plan containing price, landed cost, fees, break-even CPA, target CPA, break-even ROAS, max budget and stop conditions |
| Rules can't change after spending | Plan is frozen and fingerprinted at creation; re-testing a killed product requires a written justification of what is *materially different* |
| Inconclusive → stop and request approval | Reaching the budget without a clear pass ends the test as `inconclusive`; any further spend is a new approval |
| *(added)* No real money on simulated or unevidenced products | Plan refused if product is simulated, failed knockouts, or evidence confidence < 60% *(proposal — confirm)* |

## Ongoing quality monitoring (owner 2026-12-07, revised)
- Any safety complaint → immediate pause + critical alert.
- 2 quality complaints from different orders within any 20 consecutive delivered orders → pause + alert.
- 3 quality complaints within any 30 consecutive delivered orders → pause + alert.
- Windows slide over all orders and never reset.
- A significant increase in refunds, chargebacks or not-as-described complaints → investigation flag (no pause).
- Pauses are not terminations. You review the evidence and decide whether to resume. There is no automatic
  resume, supplier change or spending.
- Details: docs/ACTIVATION_REVIEW.md §2.

## Interpretation I made (please confirm)
"Stop immediately if CPA exceeds break-even CPA after spending at least 1.5× target CPA
**without a purchase**": with zero purchases CPA is undefined, so I split it into two rules:
1. Zero purchases at 1.5× target CPA (or $30, whichever is lower) → kill.
2. One or more purchases, spend ≥ 1.5× target CPA, and actual CPA > break-even CPA → kill.

Target CPA defaults to 70% of break-even CPA, which keeps 30% of contribution as profit.
