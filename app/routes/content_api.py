"""API for the owner's external AI content-production system.

Scope is deliberately narrow: read the active organic test, log produced videos, report metrics,
get UTM tracking links. It acts as `agent:content` and goes through the same rules as everything
else (provenance, licence, AI label, repeat detection). It cannot approve, extend, start tests,
change products, or spend money.
"""
import hashlib
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.activation import is_active
from app.content_budget import ContentBudgetError, record_usage
from app.config import get_settings
from app.db import get_db
from app.models import OrganicTest
from app.organic import service as org
from app.organic.evaluate import COUNTED
from app.testing.rules import RULES

ACTOR = "agent:content"
router = APIRouter(prefix="/api/content")


def require_content_token(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> None:
    expected = get_settings().content_api_token_hash
    token = authorization.removeprefix("Bearer ").strip()
    if not expected or not token or not hmac.compare_digest(
            hashlib.sha256(token.encode()).hexdigest(), expected):
        audit.record(db, ACTOR, "content_api.auth", "denied")
        db.commit()
        raise HTTPException(401, "invalid content token")
    if not is_active(db):
        raise HTTPException(423, "system not activated by the owner")


auth = [Depends(require_content_token)]


@router.get("/active", dependencies=auth)
def active(db: Session = Depends(get_db)):
    out = []
    for t in db.scalars(select(OrganicTest).where(OrganicTest.status == "yellow")):
        posts = org._posts(db, t)
        target = RULES.organic_posts_target + (RULES.organic_extension_posts if t.extended else 0)
        out.append({
            "organic_test_id": t.id, "product_id": t.product_id, "product_name": t.product.name,
            "product_description": t.product.description, "category": t.product.category,
            "ends_at": t.ends_at.isoformat(), "original_posts": org.original_posts(db, t), "target": target,
            "used_hooks": [{"hook": p.hook, "angle": p.angle} for p in posts],
            "allowed_angles": org.ANGLES, "allowed_media_sources": org.MEDIA_SOURCES,
            "rules": ["AI footage may not depict the product or its function; demos = real supplier footage",
                      "supplier footage only when checked to accurately represent the actual product",
                      "compete on story and hook; do not simply repost supplier footage with new captions",
                      "licence/permission reference required", "AI-generated/mixed content must carry the AI label",
                      "same hook + angle = repeat (not counted)", "no unverifiable or misleading claims"],
        })
    return out


class PostIn(BaseModel):
    hook: str
    angle: str
    platforms: list[str]
    media_source: str
    license_ref: str
    depicts_product: bool = True
    ai_label_applied: bool = False
    url: str = ""
    footage_accuracy_checked: bool = False
    concept: str = Field(default="", description="story / problem / use case / emotional angle")
    product_url: str | None = Field(default=None, description="https product page URL to build tracking links")


@router.post("/organic/{tid}/posts", dependencies=auth, status_code=201)
def add_post(tid: int, body: PostIn, db: Session = Depends(get_db)):
    try:
        p = org.add_post(db, tid, hook=body.hook, angle=body.angle, platforms=body.platforms,
                         media_source=body.media_source, license_ref=body.license_ref,
                         depicts_product=body.depicts_product, ai_label_applied=body.ai_label_applied,
                         url=body.url, footage_accuracy_checked=body.footage_accuracy_checked,
                         concept=body.concept, actor=ACTOR)
        links = {}
        if body.product_url:
            t = db.get(OrganicTest, tid)
            links = {pl: org.tracking_url(body.product_url, pl, t, p) for pl in body.platforms}
    except org.OrganicError as e:
        raise HTTPException(422, str(e)) from e
    return {"post_id": p.id, "creative_code": p.creative_code, "is_original": p.is_original,
            "tracking_links": links}


class MetricsIn(BaseModel):
    platform: str
    post_id: int | None = None
    source_note: str
    values: dict[str, int]


@router.post("/organic/{tid}/metrics", dependencies=auth, status_code=201)
def add_metrics(tid: int, body: MetricsIn, db: Session = Depends(get_db)):
    unknown = set(body.values) - set(COUNTED)
    if unknown:
        raise HTTPException(422, f"unknown metrics {sorted(unknown)}; allowed: {COUNTED}")
    try:
        m = org.record_metrics(db, tid, body.platform, body.values, body.source_note,
                               post_id=body.post_id, actor=ACTOR)
    except org.OrganicError as e:
        raise HTTPException(422, str(e)) from e
    return {"metric_id": m.id, "genuine_visits": m.page_visits}


@router.get("/organic/{tid}/performance", dependencies=auth)
def performance(tid: int, db: Session = Depends(get_db)):
    t = db.get(OrganicTest, tid)
    if t is None:
        raise HTTPException(404, "unknown organic test")
    return org.creative_performance(db, t)


class UsageIn(BaseModel):
    tool: str
    cost_cents: int
    videos_generated: int
    organic_test_id: int | None = None
    note: str = ""


@router.post("/usage", dependencies=auth, status_code=201)
def usage(body: UsageIn, db: Session = Depends(get_db)):
    """Report consumption of ALREADY APPROVED and purchased credits. This endpoint cannot buy anything."""
    try:
        u = record_usage(db, tool=body.tool, cost_cents=body.cost_cents, videos_generated=body.videos_generated,
                         organic_test_id=body.organic_test_id, note=body.note, actor=ACTOR)
    except ContentBudgetError as e:
        raise HTTPException(422, str(e)) from e
    return {"usage_id": u.id}
