"""Owner-defined kill, scaling and capital rules (2026-12-06).

These values live in code on purpose: no agent, API call or dashboard form can change them.
Changing a rule is a code change, made by the owner, recorded in git, and it never applies
retroactively to a test that has already started (each test stores the rules_version it ran under).
"""
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

D = Decimal
RULES_VERSION = "owner-2026-12-07"


@dataclass(frozen=True)
class Rules:
    # 1. Advertising kill rules
    max_test_budget: Decimal = D("50")            # per product, hard cap
    no_purchase_stop_spend: Decimal = D("30")     # stop at $30 spent with zero purchases
    cpa_check_multiple: Decimal = D("1.5")        # evaluate CPA vs break-even after 1.5x target CPA
    # 2. Product kill rules
    min_contribution_margin_pre_ads_pct: Decimal = D("25")
    min_break_even_cpa: Decimal = D("15")         # CONFIRMED by owner 2026-12-06
    max_ship_days: int = 15                       # PROPOSED by Claude - owner to confirm
    # No money on a product whose score is mostly unbacked by real (non-simulated) evidence
    min_evidence_confidence_to_test: float = 0.6     # PROPOSED - owner to confirm
    # Target CPA default = this share of break-even CPA (leaves 30% of contribution as profit)
    target_cpa_share_of_break_even: Decimal = D("0.70")
    # 3. Scaling rules
    min_verified_orders_to_scale: int = 5
    max_refund_rate_to_scale: Decimal = D("0.05")      # PROPOSED - owner to confirm
    max_complaint_rate_to_scale: Decimal = D("0.05")   # PROPOSED - owner to confirm
    min_distinct_order_days_to_scale: int = 3          # PROPOSED definition of "repeatable"
    # 5. Organic validation (owner 2026-12-06) - must pass GREEN before any paid test
    organic_days: int = 14
    organic_posts_target: int = 28                # original pieces of content (2/day)
    organic_extension_days: int = 7
    organic_extension_posts: int = 14
    organic_max_extensions: int = 1               # never indefinite
    green_min_purchases: int = 1
    green_min_checkouts: int = 5
    adequate_traffic_page_visits: int = 250       # CONFIRMED - genuine unique visitors only
    interest_min_add_to_carts: int = 3            # CONFIRMED
    interest_min_checkouts: int = 2               # CONFIRMED
    interest_min_purchases: int = 1               # CONFIRMED
    max_excluded_traffic_share: float = 0.30      # CONFIRMED as a WARNING threshold (flag + investigate), never a rejection
    max_active_organic_products: int = 1          # CONFIRMED - one product until pipeline is proven
    # No physical inspection (owner decision): a supplier risk assessment must be "acceptable",
    # or the owner approves an exception (CONFIRMED 2026-12-07). Score thresholds: app/suppliers/risk.py
    # 6. Ongoing quality monitoring (CONFIRMED 2026-12-07) - automatic PAUSE, never termination.
    #    Rolling windows over ALL delivered orders: the window never resets after the first orders.
    quality_window_short_orders: int = 20         # 2 quality complaints from different orders in any 20
    quality_window_short_min_orders: int = 2
    quality_window_long_orders: int = 30          # 3 quality complaints in any 30
    quality_window_long_min_complaints: int = 3
    #    "Significant increase" in refunds / chargebacks / not-as-described -> flag for investigation
    trend_recent_orders: int = 20                 # PROPOSED: latest 20 delivered orders ...
    trend_min_events: int = 2                     # PROPOSED: ... with at least 2 events ...
    trend_multiplier: float = 2.0                 # PROPOSED: ... at >= 2x the earlier rate
    trend_min_baseline_orders: int = 20           # PROPOSED: below this, any 2 events in the recent window flag
    # 7. Content generation budget (CONFIRMED 2026-12-07): max, not permission; every purchase approved
    content_budget_cap_cents: int = 10_000
    # 8. Claude API (CONFIRMED 2026-12-08): technically enforced monthly ceiling, reserved before every call.
    #    Config may lower it, never raise it (app/ai/budget.py). Counts inside the $500 (PROPOSED, see below).
    ai_monthly_limit_cents: int = 2_000
    min_extension_reason_chars: int = 30
    # 4. Capital protection (USD cents)
    max_total_experimental_ads_cents: int = 15_000
    emergency_reserve_cents: int = 10_000
    starting_capital_cents: int = 50_000


RULES = Rules()

# Which owner rules are Claude's proposals still awaiting confirmation (shown in the dashboard)
UNCONFIRMED = MappingProxyType({
    "max_ship_days": "Defines 'acceptable shipping times'",
    "supplier_risk_acceptable_max": "PROVISIONAL, unvalidated: >30 supplier risk points = concerning; weights are estimates",
    "trend_multiplier": "'Significant increase' = latest 20 delivered orders have >= 2 events at >= 2x the earlier rate",
    "ai_spend_in_capital": "Claude API spend is booked in the ledger and counts against the $500 and the $100 reserve",
    "policy_current_days": "An official CJ policy page counts as 'current' if read within the last 90 days",
    "min_evidence_confidence_to_test": "Share of judgement criteria backed by real evidence before any test",
    "max_refund_rate_to_scale": "Defines 'acceptable refund rate'",
    "max_complaint_rate_to_scale": "Defines 'acceptable complaint rate'",
    "min_distinct_order_days_to_scale": "Defines 'evidence results are repeatable'",
})


QUALITY_COMPLAINTS = ("damage", "defect", "not_as_described", "poor_materials", "appearance_mismatch",
                      "function_mismatch", "other_quality")   # tracked separately; not_as_described = misleading description
SAFETY_COMPLAINTS = ("safety",)
OTHER_COMPLAINTS = ("shipping_delay", "wrong_item", "other")

# Owner-chosen focus categories (2026-12-06). Research is restricted to these.
FOCUS_CATEGORIES = ("Home organization", "Cleaning tools", "Travel accessories")
