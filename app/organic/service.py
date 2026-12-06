from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import ContentPost, OrganicMetric, OrganicTest, Product
from app.organic.evaluate import TRACKED, Totals, decide, extension_end
from app.testing.rules import RULES, RULES_VERSION

PLATFORMS = ("tiktok", "instagram", "youtube")
ANGLES = ("problem", "demo", "before_after", "story", "comparison", "how_to", "objection", "ugc_reaction", "other")


class OrganicError(Exception):
    pass


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def start(db: Session, product: Product, actor: str = "owner") -> OrganicTest:
    if product.is_simulated:
        raise OrganicError("simulated products cannot be tested")
    from app.research.scoring import latest_score
    sc = latest_score(db, product.id)
    if sc is None:
        raise OrganicError("score the product first (economics must pass before content is made)")
    if sc.knockouts:
        raise OrganicError("product fails kill rules: " + "; ".join(sc.knockouts))
    existing = db.scalars(select(OrganicTest).where(OrganicTest.product_id == product.id)).all()
    if any(t.status in ("running", "yellow") for t in existing):
        raise OrganicError("product already has an open organic test")
    if any(t.status == "red" for t in existing):
        raise OrganicError("product was rejected (RED) in organic testing")
    t = OrganicTest(product_id=product.id, rules_version=RULES_VERSION,
                    ends_at=datetime.now(UTC) + timedelta(days=RULES.organic_days))
    db.add(t)
    product.status = "testing"
    db.flush()
    audit.record(db, actor, "organic.started", "recorded", organic_test_id=t.id, product_id=product.id)
    db.commit()
    return t


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def add_post(db: Session, test_id: int, *, hook: str, angle: str, platforms: list[str], url: str = "",
             actor: str = "owner") -> ContentPost:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status not in ("running", "yellow"):
        raise OrganicError("organic test is not open")
    if angle not in ANGLES:
        raise OrganicError(f"angle must be one of {ANGLES}")
    bad = set(platforms) - set(PLATFORMS)
    if not platforms or bad:
        raise OrganicError(f"platforms must be from {PLATFORMS}")
    if len(hook.strip()) < 5:
        raise OrganicError("write the hook (first line / first 2 seconds)")
    dup = any(_norm(p.hook) == _norm(hook) and p.angle == angle for p in _posts(db, t))
    post = ContentPost(organic_test_id=t.id, hook=hook.strip(), angle=angle, platforms=platforms, url=url,
                       is_original=not dup)
    db.add(post)
    audit.record(db, actor, "organic.post", "recorded", organic_test_id=t.id, original=not dup)
    db.commit()
    return post


def record_metrics(db: Session, test_id: int, platform: str, values: dict[str, int], source_note: str,
                   actor: str = "owner") -> OrganicMetric:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status not in ("running", "yellow"):
        raise OrganicError("organic test is not open")
    if platform not in PLATFORMS:
        raise OrganicError(f"platform must be one of {PLATFORMS}")
    if not source_note.strip():
        raise OrganicError("say where the numbers come from (e.g. Shopify analytics, UTM organic)")
    vals = {k: int(values.get(k, 0) or 0) for k in TRACKED}
    if any(v < 0 for v in vals.values()):
        raise OrganicError("values cannot be negative")
    if vals["purchases"] > vals["checkouts"]:
        raise OrganicError("verified purchases cannot exceed started checkouts")
    prev = latest_by_platform(db, t).get(platform)
    if prev and any(vals[k] < getattr(prev, k) for k in TRACKED):
        raise OrganicError("metrics are cumulative and cannot go down")
    m = OrganicMetric(organic_test_id=t.id, platform=platform, source_note=source_note, **vals)
    db.add(m)
    audit.record(db, actor, "organic.metrics", "recorded", organic_test_id=t.id, platform=platform, **vals)
    db.commit()
    return m


# Always read children from the DB: cached relationship lists go stale (expire_on_commit=False).
def _posts(db: Session, t: OrganicTest) -> list[ContentPost]:
    return list(db.scalars(select(ContentPost).where(ContentPost.organic_test_id == t.id)
                           .order_by(ContentPost.id)))


def latest_by_platform(db: Session, t: OrganicTest) -> dict[str, OrganicMetric]:
    out = {}
    for m in db.scalars(select(OrganicMetric).where(OrganicMetric.organic_test_id == t.id)
                        .order_by(OrganicMetric.id)):
        out[m.platform] = m
    return out


def totals(db: Session, t: OrganicTest) -> Totals:
    latest = latest_by_platform(db, t).values()
    return Totals(**{k: sum(getattr(m, k) for m in latest) for k in TRACKED})


def original_posts(db: Session, t: OrganicTest) -> int:
    return sum(1 for p in _posts(db, t) if p.is_original)


def evaluate(db: Session, test_id: int, now: datetime | None = None, actor: str = "system") -> OrganicTest:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status not in ("running", "yellow"):
        raise OrganicError("organic test is not open")
    now = now or datetime.now(UTC)
    d = decide(totals(db, t), original_posts(db, t), now=now, ends_at=_aware(t.ends_at), extended=t.extended)
    if d.status != "continue":
        t.status, t.decision_reasons, t.decided_at = d.status, d.reasons, now
        p = db.get(Product, t.product_id)
        p.status = {"green": "shortlisted", "red": "rejected", "parked": "candidate", "yellow": "testing"}[d.status]
    else:
        t.decision_reasons = d.reasons
    audit.record(db, actor, "organic.evaluated", d.status, organic_test_id=t.id, reasons=d.reasons)
    db.commit()
    return t


def extend(db: Session, test_id: int, reason: str, actor: str) -> OrganicTest:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status != "yellow":
        raise OrganicError("only a YELLOW result can be extended")
    if t.extended:
        raise OrganicError(f"maximum {RULES.organic_max_extensions} extension already used")
    if len(reason.strip()) < RULES.min_extension_reason_chars:
        raise OrganicError(f"extension needs a documented reason ({RULES.min_extension_reason_chars}+ chars)")
    t.extended, t.extension_reason, t.extended_by = True, reason.strip(), actor
    t.ends_at = extension_end(_aware(t.ends_at))
    t.status, t.decided_at = "running", None
    audit.record(db, actor, "organic.extended", "recorded", organic_test_id=t.id, reason=reason,
                 new_end=t.ends_at.isoformat())
    db.commit()
    return t


def is_green(db: Session, product_id: int) -> bool:
    return db.scalar(select(OrganicTest.id).where(OrganicTest.product_id == product_id,
                                                  OrganicTest.status == "green")) is not None
