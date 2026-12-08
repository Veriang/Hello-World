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
from app.organic import creative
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
            "creative_readiness": creative.readiness(db, t.id),
            "rules": ["AI footage may not depict the product or its function; demos = real supplier footage",
                      "supplier footage only when checked to accurately represent the actual product",
                      "compete on story and hook; do not simply repost supplier footage with new captions",
                      "licence/permission reference required", "AI-generated/mixed content must carry the AI label",
                      "same hook + angle = repeat (not counted)", "no unverifiable or misleading claims",
                      "research brief + strategy before the first video; every video names its hypothesis",
                      "study competitors for patterns only: never copy their videos, scripts or branding",
                      "AI summaries are not sources: cite what was actually observed (URL + date)",
                      "collect via official APIs, licensed tools that permit it, or permitted manual reading "
                      "only: never scrape, automate browsers against terms, bypass access controls or evade "
                      "rate limits; record platform, URL, date, product/category and collection method",
                      "competitor comments are optional: if not legitimately accessible, use reviews, forums, "
                      "search trends, listing questions instead and disclose the missing source"],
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
    hypothesis_key: str = Field(default="", description="key of the strategy hypothesis this video tests")
    hypothesis: str = Field(default="", description="why this hook should work for this audience")
    target_audience: str = ""
    intended_emotion: str = ""
    call_to_action: str = ""


@router.post("/organic/{tid}/posts", dependencies=auth, status_code=201)
def add_post(tid: int, body: PostIn, db: Session = Depends(get_db)):
    try:
        p = org.add_post(db, tid, hook=body.hook, angle=body.angle, platforms=body.platforms,
                         media_source=body.media_source, license_ref=body.license_ref,
                         depicts_product=body.depicts_product, ai_label_applied=body.ai_label_applied,
                         url=body.url, footage_accuracy_checked=body.footage_accuracy_checked,
                         concept=body.concept, hypothesis_key=body.hypothesis_key, hypothesis=body.hypothesis,
                         target_audience=body.target_audience, intended_emotion=body.intended_emotion,
                         call_to_action=body.call_to_action, actor=ACTOR)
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


# ---------- creative research, strategy, learning ----------
class ResearchIn(BaseModel):
    items: list[dict] = Field(description="[{section, kind, observation, source_url, accessed_on, source_type, "
                                          "platform, collection_method (official_api|licensed_tool|"
                                          "manual_permitted), tool_name?, product_or_category, quote?, "
                                          "their_hook?, derived_from?}]")
    disclosures: list[dict] = Field(default_factory=list,
                                    description="[{source, reason}] sources that could not be accessed "
                                                "legitimately (required when no competitor comments)")


class StrategyIn(BaseModel):
    hypotheses: list[dict] = Field(description="[{key, angle, hook_idea, hypothesis, audience, emotion, cta, "
                                               "evidence: [research item numbers]}]")


class ReviewIn(BaseModel):
    result: str
    note: str


@router.post("/organic/{tid}/research", dependencies=auth, status_code=201)
def research(tid: int, body: ResearchIn, db: Session = Depends(get_db)):
    try:
        r = creative.submit_research(db, tid, body.items, ACTOR, body.disclosures)
    except creative.CreativeError as e:
        raise HTTPException(422, str(e)) from e
    return {"research_id": r.id, "items": len(r.items), "missing_sources": r.disclosures}


@router.post("/organic/{tid}/strategy", dependencies=auth, status_code=201)
def strategy(tid: int, body: StrategyIn, db: Session = Depends(get_db)):
    try:
        s = creative.submit_strategy(db, tid, body.hypotheses, ACTOR)
    except creative.CreativeError as e:
        raise HTTPException(422, str(e)) from e
    return {"strategy_id": s.id, "hypotheses": [h["key"] for h in s.hypotheses]}


@router.get("/organic/{tid}/creative", dependencies=auth)
def creative_state(tid: int, db: Session = Depends(get_db)):
    r, s = creative.latest_research(db, tid), creative.latest_strategy(db, tid)
    return {"readiness": creative.readiness(db, tid), "research": r.items if r else None,
            "missing_sources": creative.missing_sources(r), "strategy": s.hypotheses if s else None}


@router.post("/posts/{post_id}/review", dependencies=auth)
def review(post_id: int, body: ReviewIn, db: Session = Depends(get_db)):
    try:
        p = creative.review_post(db, post_id, body.result, body.note, ACTOR)
    except creative.CreativeError as e:
        raise HTTPException(422, str(e)) from e
    return {"post_id": p.id, "hypothesis_result": p.hypothesis_result}


@router.get("/learning", dependencies=auth)
def learning(db: Session = Depends(get_db)):
    """Creative results across all products/tests. Contains no money, customer or supplier data."""
    return creative.learning(db)
