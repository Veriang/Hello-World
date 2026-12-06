# US business structure, banking, payments & tax — comparison report

> **Not legal or tax advice.** This is research to prepare a conversation with a US CPA who
> handles expats (Americans abroad) and a Paraguayan *contador*. Each item is tagged:
> **[V]** verified against an official source on 2026-12-06 · **[L]** likely/general rule, verify
> with a professional · **[?]** open question that changes the answer.

## The facts that drive everything
1. Your wife is a US citizen → she is a US taxpayer on **worldwide income wherever she lives**. **[L]**
2. You are (presumably) not a US person. Bringing you into ownership pulls in foreign-partner
   rules that are expensive relative to a $500 business. **[L]**
3. Payment processors want a US taxpayer ID and a US address **where the business actually operates**.
   Shopify Payments US: physical US business address where operations primarily occur, EIN with
   name matching IRS records, and the representative's SSN or ITIN. **[V]** (help.shopify.com,
   "Bank account and personal information requirements for using Shopify Payments in the United States")
4. You live in Paraguay. Shopify Payments and Stripe do not offer direct accounts for Paraguay-based
   businesses **[L — verify on their country lists]**, so the US route through your wife is the realistic one.

## Options compared

| | A1. Wife — sole proprietorship | A2. Wife — single-member LLC | B. Joint LLC (wife + you) | C. You own a US LLC alone |
|---|---|---|---|---|
| Formation cost | $0 (EIN free from IRS) | ~$50–$300 + registered agent ~$25–150/yr, depending on state **[L]** | Same as A2 | Same as A2 |
| Federal tax treatment | Schedule C on her 1040 **[L]** | Disregarded entity → same Schedule C **[L]** | Partnership: Form 1065 + K-1s; withholding on effectively-connected income allocated to a foreign partner (Forms 8804/8805) **[L]** | Foreign-owned disregarded LLC: Form 5472 + pro-forma 1120; $25,000 penalty for failure to file **[L]** |
| Annual CPA cost (rough) | Low (part of her return) | Low | High ($800–2,000+) | Medium-high |
| Liability protection | None | Yes, if kept separate (own bank account, no commingling) | Yes | Yes |
| Shopify Payments / Stripe | Her SSN, EIN optional/recommended | Her SSN + LLC EIN | Representative needs SSN/ITIN; Shopify Balance page mentions single owner — conflicts with other pages **[V, conflicting]** | You'd need an ITIN; US address problem is worse |
| Fits $500 start? | **Best** | OK once profitable | Poor | Poor |

### Recommendation (pending professional check)
**Start as A1 — your wife as sole proprietor with a free EIN — and convert to A2 (her single-member
LLC) once a product proves positive unit economics.** Tax treatment of A1 and A2 is the same;
the LLC adds liability protection that matters once real order volume exists. Spending
$100–300 of a $500 budget on an LLC *before* knowing whether any product sells reduces the
ad test budget by 40–100%.

Your role: you can work in the business (Shopify staff account, supplier accounts under the
business). Ownership, the processor accounts, and the bank account must be **genuinely hers**,
with her real involvement and consent — processors verify the person controlling the account,
and using someone's identity as a front is the fastest way to have payouts frozen.

## Banking
- **Existing personal account:** many banks' terms limit business use of personal accounts **[L]**.
  Even if allowed, mixing makes bookkeeping and the LLC's liability shield worse.
- **Recommended:** a free, separate business checking account in her name (sole prop + EIN, or LLC later).
  Some online banks accept only LLCs/corporations, others accept sole proprietors **[?] — I'll compare
  current options when you're ready; no account will be opened without approval.**
- **Paying suppliers:** CJdropshipping is prepaid by card/PayPal from the business account; keep a
  business debit card dedicated to suppliers + ads so every transaction lands in the ledger.
- **Getting money to Paraguay:** transfers from her US account to Paraguay are ordinary. If her
  non-US accounts total > $10,000 at any point in a year, she files an FBAR **[L]**.

## Payment processing
| Processor | Key requirements | Notes |
|---|---|---|
| Shopify Payments (US) | US physical business address, EIN (name must match IRS), SSN/ITIN of representative, US bank account **[V]** | Cheapest if eligible; avoids Shopify's extra third-party gateway fee. |
| PayPal Business (US) | US identity/SSN, US address, US bank **[L]** | Add as secondary option; customers trust it. |
| Stripe (US) | US entity/person, US address, SSN/EIN **[L]** | Only needed if not using Shopify Payments. |

### ⚠️ The biggest obstacle: the address
Shopify asks for the address **where the business physically operates**. You both live in
Paraguay. A virtual mailbox or registered-agent address may be rejected, or accepted and later
flagged in a review, which can freeze payouts. **[?] Does your wife have a genuine US address
(family home, property) she can use honestly?** This answer may decide the whole payments plan.
I will not help misrepresent where the business operates.

## Taxes & compliance
**US federal (her):**
- Net profit taxed as her income; she files regardless of where she lives **[L]**.
- **Self-employment tax ≈ 15.3%** on net self-employment earnings. The Foreign Earned Income
  Exclusion can reduce *income* tax but **does not remove SE tax** **[L]**. A US–Paraguay
  totalization agreement would be the only relief; **I could not confirm one exists — check the SSA list** **[?]**.
  Plan pricing as if ~15% of profit goes to SE tax.
- 1099-K: processors report gross payments to the IRS above the current threshold **[L]**.

**Sales tax:** obligations arise per state when you have *nexus*. Remote sellers usually reach
economic nexus at ~$100,000 in sales into a state (some states also use a transaction count) **[L]**.
At our scale that is far off, except possibly the state of her US address. Shopify Tax can monitor
thresholds. Get **resale certificates** where suppliers would otherwise charge you sales tax.

**State:** if she uses a real US address, that state may require registration/income tax. If an
LLC is formed later, the formation state choice depends on that address **[?]**.

**Paraguay:** Paraguay's personal income tax (IRP) focuses on Paraguayan-source income; you
working *from* Paraguay could make some of the income Paraguayan-source, and an entity
"managed from Paraguay" raises questions **[?]**. **This needs a Paraguayan contador** before
meaningful profit flows.

**Your status (US):** if you remain a non-resident alien with no US ownership, you generally have
no US filing. Married-filing-jointly via a resident election (IRC 6013(g)) exists but brings
your worldwide income into US tax — usually not attractive; ask the CPA **[L]**.

## Questions for the professionals
1. CPA: Sole prop now → SMLLC later: any downside? Which state, given her address situation?
2. CPA: Is there a US–Paraguay totalization agreement? What's her expected SE tax?
3. CPA: Paraguay community property (*comunidad de gananciales*) — does it change who is treated
   as earning the income for US purposes (IRC 879)?
4. Contador: If I (non-US) do the work from Paraguay for her US business, what do I owe in Paraguay?
5. Contador: How should profits transferred to Paraguay be documented?

## Decisions needed from you (none are taken by the system)
- [ ] Which structure to proceed with (recommend A1 now, A2 after validation)
- [ ] Whether your wife has an honest US operating address
- [ ] Book the CPA consult (est. $150–400, requires your approval as a spend)
