"""Supplier evidence with provenance (owner rules 2026-12-07).

The AI researches and organises; it does not conclude without support. Every finding stores the source URL,
date accessed, the exact evidence (excerpt), product-specific vs supplier-wide scope, and whether it is
verified, inferred or unavailable. Assessments are built ONLY from findings, with these rules:

* Only VERIFIED findings count as evidence. INFERRED findings are shown but never satisfy a requirement.
* AI-generated summaries are never primary evidence (source type refused).
* A general CJ policy is never assumed to be an individual supplier's policy: platform-wide findings cannot
  satisfy refund / return / dispute requirements.
* Nothing is invented: verified numbers must appear verbatim in the quoted excerpt; verified findings need an
  http(s) source URL and an access date that is not in the future.
* A required item that cannot be verified is recorded as UNAVAILABLE (with where it was searched) and the
  assessment is INSUFFICIENT unless the owner approves a written exception.
"""
import re
from dataclasses import dataclass
from datetime import date

from app.suppliers.risk import SupplierEvidence

SOURCE_TYPES = ("cj_product_listing", "cj_supplier_profile", "cj_official_policy", "cj_api", "product_reviews",
                "supplier_reviews", "supplier_communication", "other_credible")
REFUSED_SOURCE_TYPES = ("ai_summary", "ai_generated", "llm")
SCOPES = ("product", "supplier", "platform_general")
STATUSES = ("verified", "inferred", "unavailable")


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    kind: str          # number|integer|date|text
    required: bool
    scopes: tuple      # scopes that may SATISFY this item


ITEMS = {i.key: i for i in (
    Item("supplier_rating", "supplier rating (0-5)", "number", True, ("supplier",)),
    Item("supplier_total_orders", "supplier total orders", "integer", True, ("supplier",)),
    Item("refund_policy", "refund policy", "text", True, ("supplier", "product")),
    Item("return_policy", "return policy", "text", True, ("supplier", "product")),
    Item("dispute_policy", "dispute policy", "text", True, ("supplier", "product")),
    Item("product_listed_since", "selling this product since (date)", "date", True, ("product",)),
    Item("product_review_count", "product review count", "integer", False, ("product",)),
    Item("latest_review_date", "latest product review date", "date", False, ("product",)),
    Item("reviews_analyzed", "reviews analysed", "integer", False, ("product",)),
    Item("negative_quality_reviews", "reviews mentioning damage/defects/poor materials/not as described",
         "integer", False, ("product",)),
    Item("response_rate_pct", "supplier response rate %", "number", False, ("supplier",)),
    Item("on_time_fulfillment_pct", "on-time fulfillment %", "number", False, ("supplier",)),
    # informational: shown with the assessment, never scored
    Item("supplier_history", "supplier public history / reviews", "text", False, ("supplier", "product")),
    Item("other", "other relevant evidence", "text", False, SCOPES),
)}

# how items map onto the scoring dataclass
_REQ_MAP = {"supplier_rating": "rating", "supplier_total_orders": "total_orders", "refund_policy": "refund_policy",
            "return_policy": "return_policy", "dispute_policy": "dispute_policy",
            "product_listed_since": "months_selling_this_product"}
_AVAIL_MAP = {"product_review_count": "product_reviews_count", "negative_quality_reviews": "negative_quality_reviews",
              "response_rate_pct": "response_rate_pct", "on_time_fulfillment_pct": "on_time_fulfillment_pct"}


class EvidenceError(ValueError):
    pass


def _num_in_text(value: str, text: str) -> bool:
    flat = text.replace(",", "")
    v = value.replace(",", "").strip()
    v = v[:-2] if v.endswith(".0") else v
    return re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", flat) is not None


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
    if source_type == "cj_official_policy" and scope != "platform_general":
        raise EvidenceError("an official CJ policy is platform-wide; record it with scope platform_general "
                            "(it is not assumed to be this supplier's policy)")
    if accessed_on and accessed_on > today:
        raise EvidenceError("access date is in the future")
    spec = ITEMS[item]
    value = (value or "").strip()
    if status == "unavailable":
        if len(note.strip()) < 15:
            raise EvidenceError("say where you searched and why it could not be verified (15+ chars)")
        return ""
    if not source_url.startswith(("https://", "http://")):
        raise EvidenceError("a source URL (http/https) is required")
    if accessed_on is None:
        raise EvidenceError("record the date the source was accessed")
    if len(excerpt.strip()) < 10:
        raise EvidenceError("quote the exact evidence found (10+ chars)")
    if status == "inferred" and len(note.strip()) < 15:
        raise EvidenceError("explain what the inference is based on (15+ chars); inferred findings never count "
                            "as verified evidence")
    if not value:
        raise EvidenceError("value required")
    try:
        if spec.kind == "number":
            float(value.replace(",", ""))
        elif spec.kind == "integer":
            int(value.replace(",", ""))
        elif spec.kind == "date":
            date.fromisoformat(value)
    except ValueError:
        raise EvidenceError(f"{spec.label}: value must be a {spec.kind}") from None
    if status == "verified" and spec.kind in ("number", "integer") and not _num_in_text(value, excerpt):
        raise EvidenceError(f"the value {value} does not appear in the quoted evidence; never record a number "
                            "the source does not show")
    return value


def build_evidence(findings: list, today: date) -> tuple[SupplierEvidence, list[dict]]:
    """Latest finding per item wins. Returns scoring input + a provenance table for display."""
    latest: dict[str, object] = {}
    for f in sorted(findings, key=lambda f: f.id):
        latest[f.item] = f
    supplier = next((f.supplier_name for f in reversed(sorted(findings, key=lambda f: f.id)) if f.supplier_name),
                    "unknown")
    ev = SupplierEvidence(supplier_name=supplier)
    table: list[dict] = []
    for key, spec in ITEMS.items():
        f = latest.get(key)
        counts, why = False, ""
        if f is None:
            why = "no finding recorded"
        elif f.status == "unavailable":
            why = f"unavailable: {f.note}"
        elif f.status == "inferred":
            why = "only inferred, not verified"
        elif f.scope not in spec.scopes:
            why = ("CJ general policy - not verified to be this supplier's policy" if f.scope == "platform_general"
                   else f"{f.scope}-level evidence does not cover this item")
        else:
            counts = True
        if f is not None:
            table.append({"item": spec.label, "key": key, "value": f.value, "status": f.status, "scope": f.scope,
                          "source_type": f.source_type, "source_url": f.source_url,
                          "accessed_on": f.accessed_on.isoformat() if f.accessed_on else "",
                          "excerpt": f.excerpt, "note": f.note, "counts": counts, "why_not": why,
                          "finding_id": f.id})
        if key in ("supplier_history", "other"):
            continue
        if counts:
            v = f.value
            if key == "product_listed_since":
                ev.months_selling_this_product = round((today - date.fromisoformat(v)).days / 30.4, 1)
            elif key == "latest_review_date":
                ev.latest_review_date = date.fromisoformat(v)
            elif key == "reviews_analyzed":
                ev.reviews_analyzed = int(v.replace(",", ""))
            else:
                field_ = _REQ_MAP.get(key) or _AVAIL_MAP[key]
                cast = float if spec.kind == "number" else int if spec.kind == "integer" else str
                setattr(ev, field_, cast(v.replace(",", "")) if cast is not str else v)
            if f.source_url not in ev.sources:
                ev.sources.append(f.source_url)
        else:
            field_ = _REQ_MAP.get(key) or _AVAIL_MAP.get(key)
            if f is not None and f.status == "unavailable" and key in _AVAIL_MAP:
                ev.unavailable[_AVAIL_MAP[key]] = f.note
            elif field_:
                ev.missing_reasons[field_] = why
    if ev.negative_quality_reviews is not None and ev.reviews_analyzed is None:
        ev.negative_quality_reviews = None
        ev.missing_reasons["negative_quality_reviews"] = "count of reviews analysed not verified"
    return ev, table
