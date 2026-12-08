"""Supplier evidence with provenance (owner rules 2026-12-07, revised 2026-12-08).

The AI researches and organises; it does not conclude without support. Every finding stores the source URL,
date accessed, the exact evidence (excerpt), product-specific vs supplier-wide scope, and whether it is
verified, inferred or unavailable. Assessments are built ONLY from findings.

Evidence levels (shown per item on the dashboard):
  verified  directly supported by a reliable source AND meets the minimum standard
  limited   real but insufficient to establish reliability (inferred only, below a minimum, small sample,
            wrong scope, CJ policy not shown to apply, stale policy)
  none      not found / cannot be verified (no finding, or recorded unavailable)
ACCEPTABLE requires every required item at level VERIFIED. Filling every field is not enough: placeholder
values, excerpts that only repeat the value, and numbers absent from the quote are refused.

Sales evidence hierarchy (2026-12-08):
  1. verified product-specific order volume (CJ listing / CJ API)
  2. product reviews with dates and credible purchase indicators
  3. verified supplier sales history for the exact product (supplier statement / other credible source)
  4. listing age - supporting context only, NEVER proof of sales
Fewer than 30 documented orders OF THIS PRODUCT, or no verifiable product order volume, = INSUFFICIENT
(limited evidence). The supplier's store-wide total is never used as product orders. Sales volume is never
estimated from listing age.

CJ official policy counts for refund / return / dispute only when ALL of these are verified:
  * CJ is the seller / responsible fulfillment party for this product (finding `fulfillment_role`
    = cj_seller_fulfiller, from an official CJ source);
  * the policy finding is recorded with scope `product` and a note saying why it applies to this product
    and transaction;
  * it was accessed from an official CJ host within POLICY_CURRENT_DAYS;
  * the exact wording is quoted.
Otherwise a CJ policy is platform-general context and never stands in for the supplier's policy.
"""
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse

from app.suppliers.risk import MIN_PRODUCT_ORDERS, MIN_PRODUCT_REVIEWS, SMALL_REVIEW_SAMPLE, SupplierEvidence

SOURCE_TYPES = ("cj_product_listing", "cj_supplier_profile", "cj_official_policy", "cj_api", "product_reviews",
                "supplier_reviews", "supplier_communication", "other_credible")
REFUSED_SOURCE_TYPES = ("ai_summary", "ai_generated", "llm")
SCOPES = ("product", "supplier", "platform_general")
STATUSES = ("verified", "inferred", "unavailable")
LEVELS = ("verified", "limited", "none")

FULFILLMENT_ROLES = {
    "cj_seller_fulfiller": "CJ is the seller / responsible fulfillment party",
    "cj_marketplace_intermediary": "CJ is a marketplace / intermediary only",
    "third_party_cj_fulfillment": "third-party supplier using CJ fulfillment",
}
OFFICIAL_CJ_HOST = "cjdropshipping.com"

# minimums MIN_PRODUCT_ORDERS / MIN_PRODUCT_REVIEWS / SMALL_REVIEW_SAMPLE live in risk.py
POLICY_CURRENT_DAYS = 90         # PROPOSED: an official policy page must have been read within 90 days
MIN_POLICY_EXCERPT = 40          # policies need the actual wording, not a label

PLACEHOLDERS = {"n/a", "na", "n a", "none", "unknown", "not found", "not available", "tbd", "todo", "", "?",
                "null", "nil", "see source", "see link", "various", "same", "yes", "no", "ok", "x"}


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    kind: str          # number|integer|date|text|choice
    required: bool
    scopes: tuple      # scopes that may SATISFY this item


ITEMS = {i.key: i for i in (
    Item("supplier_rating", "supplier rating (0-5)", "number", True, ("supplier",)),
    Item("supplier_total_orders", "supplier STORE-WIDE total orders (all products - not this product's sales)",
         "integer", True, ("supplier",)),
    Item("product_order_count", "orders of THIS product (documented sales volume, min 30)", "integer", True,
         ("product",)),
    Item("refund_policy", "refund policy", "text", True, ("supplier", "product")),
    Item("return_policy", "return policy", "text", True, ("supplier", "product")),
    Item("dispute_policy", "dispute policy", "text", True, ("supplier", "product")),
    Item("fulfillment_role", "who sells / fulfils this product (CJ seller, CJ marketplace, third party)",
         "choice", False, ("product",)),
    Item("product_review_count", "product review count (min 10 where reviews exist)", "integer", False,
         ("product",)),
    Item("verified_purchase_reviews", "reviews with a purchase indicator (e.g. 'verified purchase')", "integer",
         False, ("product",)),
    Item("latest_review_date", "latest product review date", "date", False, ("product",)),
    Item("reviews_analyzed", "reviews analysed", "integer", False, ("product",)),
    Item("negative_quality_reviews", "reviews mentioning damage/defects/poor materials/not as described",
         "integer", False, ("product",)),
    Item("response_rate_pct", "supplier response rate %", "number", False, ("supplier",)),
    Item("on_time_fulfillment_pct", "on-time fulfillment %", "number", False, ("supplier",)),
    Item("product_listed_since", "listing date - LISTING AGE ONLY, never proof of sales", "date", False,
         ("product",)),
    # informational: shown with the assessment, never scored
    Item("supplier_history", "supplier public history / reviews", "text", False, ("supplier", "product")),
    Item("other", "other relevant evidence", "text", False, SCOPES),
)}
INFORMATIONAL = ("supplier_history", "other")
POLICY_ITEMS = ("refund_policy", "return_policy", "dispute_policy")


def sales_evidence_level(item: str, source_type: str) -> str:
    """Where a finding sits in the owner's sales-evidence hierarchy (display only)."""
    if item == "product_order_count":
        return ("1 - verified product order volume" if source_type in ("cj_product_listing", "cj_api")
                else "3 - supplier sales history for this exact product")
    if item in ("product_review_count", "verified_purchase_reviews", "latest_review_date"):
        return "2 - dated product reviews / purchase indicators"
    if item == "product_listed_since":
        return "4 - listing age (context only)"
    return ""


_REQ_MAP = {"supplier_rating": "rating", "supplier_total_orders": "total_orders",
            "product_order_count": "product_orders", "refund_policy": "refund_policy",
            "return_policy": "return_policy", "dispute_policy": "dispute_policy"}
_AVAIL_MAP = {"product_review_count": "product_reviews_count", "negative_quality_reviews": "negative_quality_reviews",
              "response_rate_pct": "response_rate_pct", "on_time_fulfillment_pct": "on_time_fulfillment_pct"}


class EvidenceError(ValueError):
    pass


def _num_in_text(value: str, text: str) -> bool:
    flat = text.replace(",", "")
    v = value.replace(",", "").strip()
    v = v[:-2] if v.endswith(".0") else v
    return re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", flat) is not None


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9%.?/ ]", " ", s.lower()).split())


def is_official_cj(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return url.startswith("https://") and (host == OFFICIAL_CJ_HOST or host.endswith("." + OFFICIAL_CJ_HOST))


def validate(*, item: str, value: str, source_url: str, source_type: str, accessed_on: date | None,
             excerpt: str, scope: str, status: str, note: str, today: date) -> str:
    """Returns the normalised value or raises EvidenceError."""
    if source_type.lower() in REFUSED_SOURCE_TYPES:
        raise EvidenceError("an AI-generated summary is never primary evidence: cite the original source")
    if item not in ITEMS:
        raise EvidenceError(f"unknown evidence item; use one of {tuple(ITEMS)}")
    if source_type not in SOURCE_TYPES:
        raise EvidenceError(f"source type must be one of {SOURCE_TYPES}")
    if scope not in SCOPES:
        raise EvidenceError(f"scope must be one of {SCOPES}")
    if status not in STATUSES:
        raise EvidenceError(f"status must be one of {STATUSES}")
    if accessed_on and accessed_on > today:
        raise EvidenceError("access date is in the future")
    spec = ITEMS[item]
    value, excerpt, note = (value or "").strip(), (excerpt or "").strip(), (note or "").strip()
    if status == "unavailable":
        if len(note) < 15:
            raise EvidenceError("say where you searched and why it could not be verified (15+ chars)")
        return ""
    # ---- what the item may be backed by ----
    if item == "product_order_count":
        if scope != "product":
            raise EvidenceError("product order count must be product-specific; a supplier's store-wide total "
                                "is recorded as supplier_total_orders and never counts as product orders")
        if source_type in ("cj_supplier_profile", "supplier_reviews", "cj_official_policy"):
            raise EvidenceError("a supplier profile / supplier reviews show store-wide figures, not orders of "
                                "this product")
    if source_type == "cj_official_policy":
        if not is_official_cj(source_url):
            raise EvidenceError(f"an official CJ policy must come from an official https {OFFICIAL_CJ_HOST} page")
        if scope == "supplier":
            raise EvidenceError("a CJ policy is CJ's, not the supplier's: use scope platform_general, or scope "
                                "product when CJ is verified as the seller/fulfiller of this product")
        if scope == "product" and len(note) < 30:
            raise EvidenceError("explain why this CJ policy applies to this product and transaction (30+ chars)")
    if item == "fulfillment_role":
        if value not in FULFILLMENT_ROLES:
            raise EvidenceError(f"fulfillment role must be one of {tuple(FULFILLMENT_ROLES)}")
        if status == "verified" and not (source_type in ("cj_product_listing", "cj_api", "cj_official_policy")
                                         and is_official_cj(source_url)):
            raise EvidenceError("CJ's role for a product can only be verified from an official CJ source "
                                f"({OFFICIAL_CJ_HOST} listing, API or policy)")
    # ---- no fill-in ----
    if not value:
        raise EvidenceError("value required")
    if _norm(value) in PLACEHOLDERS or _norm(excerpt) in PLACEHOLDERS:
        raise EvidenceError("placeholder values (n/a, unknown, none, ...) are not evidence: record the item as "
                            "unavailable and say where you searched")
    if _norm(excerpt) == _norm(value):
        raise EvidenceError("the excerpt only repeats the value: quote the source's own words around it")
    # ---- provenance ----
    if not source_url.startswith(("https://", "http://")):
        raise EvidenceError("a source URL (http/https) is required")
    if accessed_on is None:
        raise EvidenceError("record the date the source was accessed")
    if len(excerpt) < 10:
        raise EvidenceError("quote the exact evidence found (10+ chars)")
    if status == "inferred" and len(note) < 15:
        raise EvidenceError("explain what the inference is based on (15+ chars); inferred findings never count "
                            "as verified evidence")
    try:
        if spec.kind == "number":
            float(value.replace(",", ""))
        elif spec.kind == "integer":
            if int(value.replace(",", "")) < 0:
                raise ValueError
        elif spec.kind == "date":
            date.fromisoformat(value)
    except ValueError:
        raise EvidenceError(f"{spec.label}: value must be a {spec.kind}") from None
    if spec.kind == "date" and date.fromisoformat(value) > today:
        raise EvidenceError(f"{spec.label}: date is in the future")
    if item in POLICY_ITEMS and status == "verified":
        if len(value) < 10:
            raise EvidenceError("summarise the policy terms (10+ chars)")
        if len(excerpt) < MIN_POLICY_EXCERPT:
            raise EvidenceError(f"quote the policy wording itself ({MIN_POLICY_EXCERPT}+ chars), not a label")
    if status == "verified" and spec.kind in ("number", "integer") and not _num_in_text(value, excerpt):
        raise EvidenceError(f"the value {value} does not appear in the quoted evidence; never record a number "
                            "the source does not show")
    return value


def _row(spec: Item, f, level: str, why: str) -> dict:
    return {"item": spec.label, "key": spec.key, "required": spec.required, "level": level, "why": why,
            "value": f.value if f else "", "status": f.status if f else "", "scope": f.scope if f else "",
            "source_type": f.source_type if f else "", "source_url": f.source_url if f else "",
            "accessed_on": f.accessed_on.isoformat() if f and f.accessed_on else "",
            "excerpt": f.excerpt if f else "", "note": f.note if f else "",
            "hierarchy": sales_evidence_level(spec.key, f.source_type) if f else "",
            "counts": level == "verified", "why_not": "" if level == "verified" else why,
            "finding_id": f.id if f else None}


def _int(v: str) -> int:
    return int(v.replace(",", ""))


def _level(key: str, spec: Item, f, latest: dict, today: date) -> tuple[str, str]:
    """Evidence level of the latest finding for one item."""
    if f is None:
        return "none", "no finding recorded"
    if f.status == "unavailable":
        return "none", f"unavailable: {f.note}"
    if f.status == "inferred":
        return "limited", "only inferred, not verified"
    if f.source_type == "cj_official_policy" and key in POLICY_ITEMS:
        if f.scope != "product":
            return "limited", "CJ general policy - not shown to apply to this product (not the supplier's policy)"
        role = latest.get("fulfillment_role")
        if role is None or role.status != "verified":
            return "limited", "CJ policy recorded, but CJ's role for this product is not verified"
        if role.value != "cj_seller_fulfiller":
            return "limited", (f"{FULFILLMENT_ROLES[role.value]}: CJ's policy is not the supplier's policy")
        age = (today - f.accessed_on).days
        if age > POLICY_CURRENT_DAYS:
            return "limited", f"policy read {age} days ago (> {POLICY_CURRENT_DAYS}); re-check the current version"
        return "verified", "official CJ policy; CJ verified as seller/fulfiller of this product"
    if f.scope not in spec.scopes:
        return "limited", f"{f.scope}-level evidence does not cover this item"
    if key == "product_order_count":
        store = latest.get("supplier_total_orders")
        if store is not None and store.status == "verified" and _int(store.value) == _int(f.value):
            return "limited", ("same number as the supplier's store-wide total orders - looks like store orders, "
                               "not orders of this product")
        if _int(f.value) < MIN_PRODUCT_ORDERS:
            return "limited", f"{f.value} documented orders of this product (minimum {MIN_PRODUCT_ORDERS})"
    if key == "product_review_count" and _int(f.value) < MIN_PRODUCT_REVIEWS:
        return "limited", f"{f.value} product reviews (minimum {MIN_PRODUCT_REVIEWS} where reviews are available)"
    if key == "reviews_analyzed" and _int(f.value) < SMALL_REVIEW_SAMPLE:
        return "limited", f"only {f.value} reviews analysed (small sample, weak evidence)"
    if key == "product_listed_since":
        return "verified", "listing age only - supporting context, not sales evidence"
    return "verified", ""


def build_evidence(findings: list, today: date) -> tuple[SupplierEvidence, list[dict]]:
    """Latest finding per item wins. Returns scoring input + a per-item evidence table (every item, with its
    level verified / limited / none and why) for display."""
    latest: dict[str, object] = {}
    for f in sorted(findings, key=lambda f: f.id):
        latest[f.item] = f
    supplier = next((f.supplier_name for f in reversed(sorted(findings, key=lambda f: f.id)) if f.supplier_name),
                    "unknown")
    ev = SupplierEvidence(supplier_name=supplier)
    table: list[dict] = []
    for key, spec in ITEMS.items():
        f = latest.get(key)
        level, why = _level(key, spec, f, latest, today)
        ev.levels[key] = {"level": level, "why": why, "required": spec.required}
        table.append(_row(spec, f, level, why))
        if key in INFORMATIONAL:
            continue
        # a small analysed sample is still real (labelled weak) - every other limited item is not used
        usable = level == "verified" or (key == "reviews_analyzed" and f is not None and f.status == "verified")
        if usable:
            v = f.value
            if key == "product_listed_since":
                ev.listing_age_months = round((today - date.fromisoformat(v)).days / 30.4, 1)
            elif key == "latest_review_date":
                ev.latest_review_date = date.fromisoformat(v)
            elif key == "reviews_analyzed":
                ev.reviews_analyzed = _int(v)
            elif key == "verified_purchase_reviews":
                ev.verified_purchase_reviews = _int(v)
            elif key == "fulfillment_role":
                ev.fulfillment_role = v
            else:
                field_ = _REQ_MAP.get(key) or _AVAIL_MAP[key]
                cast = float if spec.kind == "number" else int if spec.kind == "integer" else str
                setattr(ev, field_, cast(v.replace(",", "")) if cast is not str else v)
            if f.source_url not in ev.sources:
                ev.sources.append(f.source_url)
            continue
        field_ = _REQ_MAP.get(key) or _AVAIL_MAP.get(key)
        if not field_:
            continue
        if f is not None and f.status == "unavailable" and key in _AVAIL_MAP:
            ev.unavailable[field_] = f.note
        elif level == "limited":
            ev.limited[field_] = why
        else:
            ev.missing_reasons[field_] = why
    if ev.negative_quality_reviews is not None and ev.reviews_analyzed is None:
        ev.negative_quality_reviews = None
        ev.missing_reasons["negative_quality_reviews"] = "count of reviews analysed not verified"
    return ev, table
