from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import ContentPost, OrganicMetric, OrganicTest, Product
from app.organic.evaluate import COUNTED, Totals, decide, extension_end
from app.permissions import Gate
from app.testing.rules import RULES, RULES_VERSION

PLATFORMS = ("tiktok", "instagram", "youtube")
ANGLES = ("problem", "demo", "before_after", "story", "comparison", "how_to", "objection", "other")
MEDIA_SOURCES = ("supplier_footage", "licensed_stock", "ai_generated", "mixed")
OPEN = ("yellow", "extension_review")
PAGE_REVIEW_CHECKLIST = (
    "real product images matching the supplier footage",
    "price, total shipping cost and delivery time visible before checkout",
    "return/refund policy linked",
    "no unverifiable or misleading claims",
    "loads fast and works on a phone",
    "checkout tested end to end",
)


class OrganicError(Exception):
    pass


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def active_count(db: Session) -> int:
    return len(db.scalars(select(OrganicTest.id).where(OrganicTest.status.in_(OPEN))).all())


def start(db: Session, product: Product, actor: str = "owner") -> OrganicTest:
    from app.research.scoring import latest_score
    if product.is_simulated:
        raise OrganicError("simulated products cannot be tested")
    sc = latest_score(db, product.id)
    if sc is None:
        raise OrganicError("score the product first (economics must pass before content is made)")
    if sc.knockouts:
        raise OrganicError("product fails kill rules: " + "; ".join(sc.knockouts))
    missing = [k for k in RULES.evidence_required_before_organic
               if (sc.breakdown or {}).get(k, {}).get("source", "none") in ("none", "simulated")]
    if missing:
        raise OrganicError("products are never inspected physically, so real evidence is required first for: "
                           + ", ".join(m.replace("_", " ") for m in missing))
    if active_count(db) >= RULES.max_active_organic_products:
        raise OrganicError(f"only {RULES.max_active_organic_products} active organic test(s) allowed "
                           "until the production pipeline is proven")
    existing = db.scalars(select(OrganicTest).where(OrganicTest.product_id == product.id)).all()
    if any(t.status in ("red", "red_recommended") for t in existing):
        raise OrganicError("product is RED / awaiting RED confirmation")
    if any(t.status == "parked" for t in existing) and actor != "owner":
        raise OrganicError("parked products can only be re-tested by the owner")
    t = OrganicTest(product_id=product.id, rules_version=RULES_VERSION, status="yellow",
                    ends_at=datetime.now(UTC) + timedelta(days=RULES.organic_days))
    db.add(t)
    product.status = "testing"
    db.flush()
    audit.record(db, actor, "organic.started", "recorded", organic_test_id=t.id, product_id=product.id)
    db.commit()
    return t


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def _posts(db: Session, t: OrganicTest) -> list[ContentPost]:
    return list(db.scalars(select(ContentPost).where(ContentPost.organic_test_id == t.id).order_by(ContentPost.id)))


def add_post(db: Session, test_id: int, *, hook: str, angle: str, platforms: list[str], media_source: str,
             license_ref: str, depicts_product: bool = True, ai_label_applied: bool = False, url: str = "",
             actor: str = "owner") -> ContentPost:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status != "yellow":
        raise OrganicError("organic test is not in a posting period")
    if angle not in ANGLES:
        raise OrganicError(f"angle must be one of {ANGLES}")
    if not platforms or set(platforms) - set(PLATFORMS):
        raise OrganicError(f"platforms must be from {PLATFORMS}")
    if len(hook.strip()) < 5:
        raise OrganicError("write the hook (first line / first 2 seconds)")
    if media_source not in MEDIA_SOURCES:
        raise OrganicError(f"media source must be one of {MEDIA_SOURCES}")
    if len(license_ref.strip()) < 5:
        raise OrganicError("record the licence / permission for the media (supplier permission, stock licence ID, "
                           "AI tool + commercial-use terms)")
    if media_source == "ai_generated" and depicts_product:
        raise OrganicError("AI-generated footage may not depict the product itself or what it does; product "
                           "demonstrations must use real supplier footage (misleading claims are prohibited)")
    if media_source in ("ai_generated", "mixed") and not ai_label_applied:
        raise OrganicError("AI-generated content must carry the platform's AI-generated label")
    dup = any(_norm(p.hook) == _norm(hook) and p.angle == angle for p in _posts(db, t))
    post = ContentPost(organic_test_id=t.id, hook=hook.strip(), angle=angle, platforms=platforms, url=url,
                       is_original=not dup, media_source=media_source, license_ref=license_ref.strip(),
                       depicts_product=depicts_product, ai_label_applied=ai_label_applied, produced_by=actor)
    db.add(post)
    db.flush()
    post.creative_code = f"o{t.id}-c{post.id}"
    audit.record(db, actor, "organic.post", "recorded", organic_test_id=t.id, post_id=post.id,
                 original=not dup, media_source=media_source)
    db.commit()
    return post


def tracking_url(product_url: str, platform: str, test: OrganicTest, post: ContentPost | None = None) -> str:
    """UTM link per platform and creative, so visits and orders are attributed correctly."""
    if platform not in PLATFORMS:
        raise OrganicError("unknown platform")
    parts = urlsplit(product_url)
    if parts.scheme != "https":
        raise OrganicError("product URL must be https")
    q = {"utm_source": platform, "utm_medium": "organic", "utm_campaign": f"organic-{test.id}",
         "utm_content": post.creative_code if post else "bio"}
    sep = "&" if parts.query else "?"
    return product_url + sep + urlencode(q)


def _key(m) -> tuple:
    return (m.platform, m.post_id)


def latest_rows(db: Session, t: OrganicTest) -> dict[tuple, OrganicMetric]:
    out = {}
    for m in db.scalars(select(OrganicMetric).where(OrganicMetric.organic_test_id == t.id).order_by(OrganicMetric.id)):
        out[_key(m)] = m
    return out


def record_metrics(db: Session, test_id: int, platform: str, values: dict[str, int], source_note: str, *,
                   post_id: int | None = None, actor: str = "owner") -> OrganicMetric:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status not in OPEN:
        raise OrganicError("organic test is not open")
    if platform not in PLATFORMS:
        raise OrganicError(f"platform must be one of {PLATFORMS}")
    if post_id is not None and db.get(ContentPost, post_id) is None:
        raise OrganicError("unknown creative")
    if not source_note.strip():
        raise OrganicError("say where the numbers come from (e.g. Shopify analytics, UTM organic)")
    vals = {k: int(values.get(k, 0) or 0) for k in COUNTED}
    if any(v < 0 for v in vals.values()):
        raise OrganicError("values cannot be negative")
    tot = Totals(**vals)
    if tot.excluded > tot.raw_sessions:
        raise OrganicError("excluded sessions cannot exceed total sessions")
    if vals["purchases"] > vals["checkouts"]:
        raise OrganicError("verified purchases cannot exceed started checkouts")
    if vals["add_to_carts"] > tot.page_visits or vals["checkouts"] > tot.page_visits:
        raise OrganicError("add-to-carts/checkouts cannot exceed genuine visitors")
    prev = latest_rows(db, t).get((platform, post_id))
    if prev and any(vals[k] < getattr(prev, k) for k in COUNTED):
        raise OrganicError("metrics are cumulative and cannot go down")
    m = OrganicMetric(organic_test_id=t.id, platform=platform, post_id=post_id, source_note=source_note,
                      page_visits=tot.page_visits, **vals)
    db.add(m)
    audit.record(db, actor, "organic.metrics", "recorded", organic_test_id=t.id, platform=platform,
                 post_id=post_id, genuine_visits=tot.page_visits, **vals)
    db.commit()
    return m


def totals(db: Session, t: OrganicTest) -> Totals:
    rows = latest_rows(db, t).values()
    return Totals(**{k: sum(getattr(m, k) for m in rows) for k in COUNTED})


def original_posts(db: Session, t: OrganicTest) -> int:
    return sum(1 for p in _posts(db, t) if p.is_original)


def record_page_review(db: Session, test_id: int, passed_items: list[str], notes: str, actor: str = "owner"):
    t = db.get(OrganicTest, test_id)
    missing = [c for c in PAGE_REVIEW_CHECKLIST if c not in passed_items]
    t.page_review_passed = not missing
    t.page_review_notes = notes + ((" | missing: " + "; ".join(missing)) if missing else "")
    audit.record(db, actor, "organic.page_review", "passed" if not missing else "failed",
                 organic_test_id=t.id, missing=missing)
    db.commit()
    return t


def evaluate(db: Session, test_id: int, now: datetime | None = None, actor: str = "agent:ceo") -> OrganicTest:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status not in OPEN:
        raise OrganicError("organic test is not open")
    if t.status == "extension_review":
        return t   # waiting on the owner
    now = now or datetime.now(UTC)
    d = decide(totals(db, t), original_posts(db, t), now=now, ends_at=_aware(t.ends_at), extended=t.extended,
               page_review_passed=t.page_review_passed)
    t.decision_reasons = d.reasons
    if d.diagnosis:
        t.diagnosis = {"category": d.diagnosis.category, "findings": d.diagnosis.findings,
                       "funnel": d.diagnosis.funnel}
    if d.status != "yellow":
        t.status, t.decided_at = d.status, now
        p = db.get(Product, t.product_id)
        p.status = {"green": "shortlisted", "parked": "parked", "red_recommended": "testing",
                    "extension_review": "testing"}[d.status]
    if d.status == "extension_review":
        reason = "; ".join(d.reasons)
        res = Gate(db).check(actor if actor.startswith("agent:") else "agent:ceo", "organic.extend",
                             {"organic_test_id": t.id}, reason=reason,
                             expected_benefit="7 more days / up to 14 posts to separate low exposure from a bad product",
                             downside_risk="Production effort and AI generation cost for 7 more days; no ad spend")
        t.extension_approval_id = res.approval_id
    audit.record(db, actor, "organic.evaluated", d.status, organic_test_id=t.id, reasons=d.reasons)
    db.commit()
    return t


# Called by the approval queue when the owner decides on an "organic.extend" request.
def on_extension_decision(db: Session, approval, approved: bool) -> None:
    t = db.get(OrganicTest, approval.payload["organic_test_id"])
    if t is None or t.status != "extension_review" or t.extended:
        return
    if approved:
        t.extended, t.extension_reason, t.extended_by = True, approval.reason, "owner"
        t.ends_at = extension_end(_aware(t.ends_at))
        t.status, t.decided_at = "yellow", None
        audit.record(db, "owner", "organic.extended", "recorded", organic_test_id=t.id, new_end=t.ends_at.isoformat())
    else:
        t.status = "parked"
        t.decision_reasons = t.decision_reasons + ["owner declined the extension -> parked (not enough evidence to kill)"]
        db.get(Product, t.product_id).status = "parked"
        audit.record(db, "owner", "organic.parked", "recorded", organic_test_id=t.id, why="extension declined")


def confirm_red(db: Session, test_id: int, confirm: bool, note: str) -> OrganicTest:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status != "red_recommended":
        raise OrganicError("no RED recommendation to decide on")
    if len(note.strip()) < 10:
        raise OrganicError("add a short note explaining your decision")
    t.status = "red" if confirm else "parked"
    t.owner_note = note
    db.get(Product, t.product_id).status = "rejected" if confirm else "parked"
    audit.record(db, "owner", "organic.red_confirmed" if confirm else "organic.red_overruled", "recorded",
                 organic_test_id=t.id, note=note)
    db.commit()
    return t


def is_green(db: Session, product_id: int) -> bool:
    return db.scalar(select(OrganicTest.id).where(OrganicTest.product_id == product_id,
                                                  OrganicTest.status == "green")) is not None
