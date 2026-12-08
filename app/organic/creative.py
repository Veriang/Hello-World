"""Creative research and hypotheses (owner rules 2026-12-07).

Before the first video of an organic test the content system must submit:
1. a RESEARCH BRIEF with sourced observations in four sections (competitor content, customer language,
   product use cases, market positioning);
2. a STRATEGY of several distinct angles, each a hypothesis grounded in specific research items.

Every video then names the hypothesis it tests (hook rationale, audience, angle, intended emotion, CTA).
After publishing, results are compared with the hypothesis, and the learning report aggregates what brings
qualified traffic, add-to-carts and purchases across ALL products and tests.

Competitor content is studied for patterns only: hooks too similar to a recorded competitor hook are refused.
Minimum counts below are PROPOSED (provisional) and live in code.

Collection (owner 2026-12-08). Every sourced observation records platform, source URL, date accessed, the
comment/question or a short paraphrase, the product/category it concerns, and HOW it was collected:
  official_api      official platform APIs and approved integrations
  licensed_tool     a licensed third-party tool whose terms permit this collection and use (tool named)
  manual_permitted  an AI operator reading publicly accessible pages, where platform terms allow it
Scraping, browser automation against platform terms, bypassing access controls and evading rate limits are
never allowed and such methods are refused. Competitor comments are NOT required: when they cannot be
accessed legitimately the brief uses public product/retailer reviews, forums, search trends, listing questions
and permitted YouTube comments instead, and must DISCLOSE every missing source with the reason.
"""
import difflib
import re
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import ContentPost, CreativeResearch, CreativeStrategy, OrganicTest

SECTIONS = {
    "competitor_content": ("same_product_video", "similar_product_video", "category_top_content", "hook_pattern",
                           "story_pattern", "visual_style", "engagement_pattern", "recurring_question"),
    "customer_language": ("competitor_comment", "product_review", "negative_review", "pre_purchase_question",
                          "alternative_complaint", "problem_statement", "purchase_hesitation",
                          "retailer_review", "forum_post", "search_trend", "listing_question"),
    "use_cases": ("problem_solved", "unexpected_use", "functional_demo", "before_after", "emotional_motivation"),
    "positioning": ("competitor_promise", "competitor_gap", "differentiator", "customer_segment", "objection"),
}
# sections that are observations of the outside world must cite a source; analysis may cite research items
SOURCED_SECTIONS = ("competitor_content", "customer_language")
ANGLES = ("problem_solution", "common_frustration", "unexpected_use_case", "educational_demo", "comparison",
          "everyday_situation", "curiosity", "objection_handling", "before_after", "story", "other")
REFUSED_SOURCE_TYPES = ("ai_summary", "ai_generated", "llm")
COLLECTION_METHODS = {
    "official_api": "official platform API / approved integration",
    "licensed_tool": "licensed third-party tool whose terms permit this collection and use",
    "manual_permitted": "manual reading of public pages where platform terms allow it",
}
# never allowed, whatever it is called
FORBIDDEN_METHOD_WORDS = ("scrap", "crawl", "headless", "automat", "bot", "selenium", "puppeteer", "playwright",
                          "bypass", "proxy rotation", "rotating", "captcha")
DISCLOSABLE_SOURCES = ("competitor_comment", "same_product_video", "similar_product_video", "product_review",
                       "retailer_review", "forum_post", "search_trend", "listing_question", "youtube_comment",
                       "other")
MIN_ITEMS_PER_SECTION = 3          # PROPOSED
MIN_COMPETITOR_SOURCES = 3         # PROPOSED: distinct URLs
MIN_STRATEGY_ANGLES = 4            # PROPOSED: distinct angles
HOOK_SIMILARITY_LIMIT = 0.80       # PROPOSED: hooks this close to a competitor hook are refused
MIN_VISITS_TO_JUDGE = 30           # PROPOSED: below this a hypothesis can only be 'inconclusive'
RESULTS = ("supported", "not_supported", "inconclusive")


class CreativeError(ValueError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", " ".join(str(s).lower().split()))


def validate_disclosures(disclosures: list[dict] | None) -> list[dict]:
    out, errs = [], []
    for i, d in enumerate(disclosures or []):
        src, why = str(d.get("source", "")).strip(), str(d.get("reason", "")).strip()
        if src not in DISCLOSABLE_SOURCES:
            errs.append(f"disclosure {i}: source must be one of {DISCLOSABLE_SOURCES}")
        elif len(why) < 15:
            errs.append(f"disclosure {i}: say why {src} could not be accessed legitimately (15+ chars)")
        else:
            out.append({"source": src, "reason": why[:500]})
    if errs:
        raise CreativeError("; ".join(errs))
    return out


def _method_problem(method: str, tool: str) -> str | None:
    m = method.lower()
    if any(w in m for w in FORBIDDEN_METHOD_WORDS):
        return ("scraping / automated browsing / bypassing access or rate limits is never allowed; use an "
                "official API, a licensed tool or permitted manual reading - or disclose the source as missing")
    if method not in COLLECTION_METHODS:
        return f"collection_method must be one of {tuple(COLLECTION_METHODS)}"
    if method == "licensed_tool" and len(tool) < 3:
        return "name the licensed tool (tool_name) whose terms permit this collection"
    return None


def validate_research(items: list[dict], today: date | None = None,
                      disclosures: list[dict] | None = None) -> list[dict]:
    today = today or datetime.now(UTC).date()
    errs, clean = [], []
    for i, it in enumerate(items):
        sec, kind = it.get("section", ""), it.get("kind", "")
        obs = str(it.get("observation", "")).strip()
        url = str(it.get("source_url", "")).strip()
        stype = str(it.get("source_type", "")).strip().lower()
        platform = str(it.get("platform", "")).strip()
        method = str(it.get("collection_method", "")).strip()
        tool = str(it.get("tool_name", "")).strip()
        subject = str(it.get("product_or_category", "")).strip()
        derived = it.get("derived_from") or []
        if sec not in SECTIONS:
            errs.append(f"item {i}: section must be one of {tuple(SECTIONS)}")
            continue
        if kind not in SECTIONS[sec]:
            errs.append(f"item {i}: kind for {sec} must be one of {SECTIONS[sec]}")
            continue
        if stype in REFUSED_SOURCE_TYPES:
            errs.append(f"item {i}: an AI-generated summary is not a source; cite what was actually observed")
            continue
        if len(obs) < 15:
            errs.append(f"item {i}: describe what was observed (15+ chars)")
            continue
        if url and not url.startswith(("https://", "http://")):
            errs.append(f"item {i}: source_url must be http(s)")
            continue
        if sec in SOURCED_SECTIONS and not url:
            errs.append(f"item {i}: {sec} observations need the source URL")
            continue
        if not url and not (isinstance(derived, list) and derived and all(
                isinstance(d, int) and 0 <= d < len(items) and d != i for d in derived)):
            errs.append(f"item {i}: cite a source URL or the research items it is derived from (derived_from)")
            continue
        if url:
            if method or sec in SOURCED_SECTIONS:
                problem = _method_problem(method, tool)
                if problem:
                    errs.append(f"item {i}: {problem}")
                    continue
            if sec in SOURCED_SECTIONS and (len(platform) < 2 or len(subject) < 3):
                errs.append(f"item {i}: record the platform and the product or category the observation is about")
                continue
        acc = it.get("accessed_on")
        if url:
            try:
                acc_d = date.fromisoformat(str(acc))
            except ValueError:
                errs.append(f"item {i}: accessed_on (YYYY-MM-DD) required with a source")
                continue
            if acc_d > today:
                errs.append(f"item {i}: accessed_on is in the future")
                continue
        clean.append({"section": sec, "kind": kind, "observation": obs, "source_url": url,
                      "source_type": stype, "accessed_on": str(acc or ""), "derived_from": derived,
                      "platform": platform[:60], "collection_method": method, "tool_name": tool[:100],
                      "product_or_category": subject[:200],
                      "quote": str(it.get("quote", "")).strip()[:500],
                      "their_hook": str(it.get("their_hook", "")).strip()[:300]})
    if errs:
        raise CreativeError("; ".join(errs))
    disc = validate_disclosures(disclosures)
    for sec in SECTIONS:
        n = sum(c["section"] == sec for c in clean)
        if n < MIN_ITEMS_PER_SECTION:
            errs.append(f"{sec}: {n} items, need at least {MIN_ITEMS_PER_SECTION} (use alternative evidence and "
                        "disclose what is missing)")
    urls = {c["source_url"] for c in clean if c["section"] == "competitor_content"}
    if len(urls) < MIN_COMPETITOR_SOURCES:
        errs.append(f"competitor_content: {len(urls)} distinct sources, need {MIN_COMPETITOR_SOURCES}")
    if not any(c["kind"] in ("negative_review", "alternative_complaint") for c in clean):
        errs.append("customer_language: include negative reviews or complaints about alternatives")
    if not any(c["kind"] == "objection" for c in clean):
        errs.append("positioning: include at least one buyer objection and how to address it honestly")
    if (not any(c["kind"] == "competitor_comment" for c in clean)
            and not any(d["source"] == "competitor_comment" for d in disc)):
        errs.append("no competitor comments in the brief: that is allowed, but disclose it (disclosures: source "
                    "competitor_comment, reason why they could not be accessed legitimately)")
    if errs:
        raise CreativeError("; ".join(errs))
    return clean


def missing_sources(r: CreativeResearch | None) -> list[dict]:
    return list(getattr(r, "disclosures", None) or []) if r else []


def submit_research(db: Session, test_id: int, items: list[dict], actor: str,
                    disclosures: list[dict] | None = None) -> CreativeResearch:
    t = db.get(OrganicTest, test_id)
    if t is None or t.status != "yellow":
        raise CreativeError("organic test is not in a posting period")
    clean = validate_research(items, disclosures=disclosures)
    r = CreativeResearch(organic_test_id=test_id, submitted_by=actor, items=clean,
                         disclosures=validate_disclosures(disclosures))
    db.add(r)
    db.flush()
    audit.record(db, actor, "creative.research", "recorded", organic_test_id=test_id, research_id=r.id,
                 items=len(clean), missing_sources=[d["source"] for d in r.disclosures])
    db.commit()
    return r


def latest_research(db: Session, test_id: int) -> CreativeResearch | None:
    return db.scalar(select(CreativeResearch).where(CreativeResearch.organic_test_id == test_id)
                     .order_by(CreativeResearch.id.desc()).limit(1))


def latest_strategy(db: Session, test_id: int) -> CreativeStrategy | None:
    return db.scalar(select(CreativeStrategy).where(CreativeStrategy.organic_test_id == test_id)
                     .order_by(CreativeStrategy.id.desc()).limit(1))


def submit_strategy(db: Session, test_id: int, hypotheses: list[dict], actor: str) -> CreativeStrategy:
    r = latest_research(db, test_id)
    if r is None:
        raise CreativeError("submit the research brief first; the strategy must be grounded in it")
    errs, clean, keys = [], [], set()
    for i, h in enumerate(hypotheses):
        key = str(h.get("key", "")).strip()
        need = {k: str(h.get(k, "")).strip() for k in ("angle", "hook_idea", "hypothesis", "audience", "emotion",
                                                       "cta")}
        ev = h.get("evidence") or []
        if not re.fullmatch(r"[a-z0-9_\-]{2,48}", key) or key in keys:
            errs.append(f"hypothesis {i}: unique key (a-z, 0-9, _ or -) required")
            continue
        if need["angle"] not in ANGLES:
            errs.append(f"hypothesis {i}: angle must be one of {ANGLES}")
            continue
        short = [k for k, v in need.items() if len(v) < (20 if k == "hypothesis" else 3)]
        if short:
            errs.append(f"hypothesis {i}: fill in {', '.join(short)} (hypothesis 20+ chars)")
            continue
        if not ev or not all(isinstance(x, int) and 0 <= x < len(r.items) for x in ev):
            errs.append(f"hypothesis {i}: cite the research items it is based on (evidence = item numbers)")
            continue
        keys.add(key)
        clean.append({"key": key, **need, "evidence": ev})
    angles = {h["angle"] for h in clean}
    if not errs and len(angles) < MIN_STRATEGY_ANGLES:
        errs.append(f"{len(angles)} distinct angles; need at least {MIN_STRATEGY_ANGLES}")
    if errs:
        raise CreativeError("; ".join(errs))
    s = CreativeStrategy(organic_test_id=test_id, research_id=r.id, submitted_by=actor, hypotheses=clean)
    db.add(s)
    db.flush()
    audit.record(db, actor, "creative.strategy", "recorded", organic_test_id=test_id, strategy_id=s.id,
                 angles=sorted(angles))
    db.commit()
    return s


def readiness(db: Session, test_id: int) -> dict:
    r, s = latest_research(db, test_id), latest_strategy(db, test_id)
    ok = bool(r and s and s.research_id == r.id)
    return {"ready": ok, "research_id": r.id if r else None, "strategy_id": s.id if s else None,
            "missing": [] if ok else (["research brief"] if r is None else []) +
            (["strategy based on the latest research"] if not (s and r and s.research_id == r.id) else []),
            "requirements": {"min_items_per_section": MIN_ITEMS_PER_SECTION,
                             "min_competitor_sources": MIN_COMPETITOR_SOURCES,
                             "min_strategy_angles": MIN_STRATEGY_ANGLES, "sections": SECTIONS, "angles": ANGLES}}


def check_post(db: Session, t: OrganicTest, *, hook: str, angle: str, hypothesis_key: str, hypothesis: str,
               target_audience: str, intended_emotion: str, call_to_action: str) -> dict:
    """Validate the creative hypothesis of one video. Returns the matching strategy entry."""
    rd = readiness(db, t.id)
    if not rd["ready"]:
        raise CreativeError("creative research and strategy are required before the first video: missing "
                            + ", ".join(rd["missing"]))
    s = latest_strategy(db, t.id)
    h = next((x for x in s.hypotheses if x["key"] == hypothesis_key), None)
    if h is None:
        raise CreativeError(f"hypothesis_key must be one of {[x['key'] for x in s.hypotheses]}")
    if angle != h["angle"]:
        raise CreativeError(f"angle '{angle}' does not match hypothesis '{hypothesis_key}' ({h['angle']})")
    missing = [n for n, v in (("hypothesis behind the hook", hypothesis), ("target audience", target_audience),
                              ("intended emotion", intended_emotion), ("call to action", call_to_action))
               if len(v.strip()) < (20 if n.startswith("hypothesis") else 3)]
    if missing:
        raise CreativeError("record for this video: " + ", ".join(missing))
    r = db.get(CreativeResearch, s.research_id)
    for it in r.items:
        theirs = it.get("their_hook") or ""
        if theirs and difflib.SequenceMatcher(None, _norm(hook), _norm(theirs)).ratio() >= HOOK_SIMILARITY_LIMIT:
            raise CreativeError("hook is too close to a competitor hook found in research; write an original one")
    return h


def review_post(db: Session, post_id: int, result: str, note: str, actor: str) -> ContentPost:
    from app.organic.service import latest_rows
    p = db.get(ContentPost, post_id)
    if p is None:
        raise CreativeError("unknown post")
    if result not in RESULTS:
        raise CreativeError(f"result must be one of {RESULTS}")
    if len(note.strip()) < 20:
        raise CreativeError("compare the actual numbers with the hypothesis (20+ chars)")
    visits = sum(m.page_visits for m in latest_rows(db, p.test).values() if m.post_id == p.id)
    if result != "inconclusive" and visits < MIN_VISITS_TO_JUDGE:
        raise CreativeError(f"only {visits} genuine visits from this video; below {MIN_VISITS_TO_JUDGE} the "
                            "result can only be 'inconclusive'")
    p.hypothesis_result, p.result_note, p.reviewed_at = result, note.strip(), datetime.now(UTC)
    audit.record(db, actor, "creative.reviewed", result, post_id=p.id, genuine_visits=visits)
    db.commit()
    return p


def learning(db: Session) -> dict:
    """What has worked across ALL products and tests. Ranked by purchases > checkouts > ATC > genuine visits;
    views never rank. Small numbers are labelled, not hidden."""
    from app.organic.service import latest_rows
    groups: dict[str, dict] = {"angle": {}, "target_audience": {}, "intended_emotion": {}, "hypothesis_key": {}}
    for t in db.scalars(select(OrganicTest)):
        rows = [m for m in latest_rows(db, t).values() if m.post_id is not None]
        for p in db.scalars(select(ContentPost).where(ContentPost.organic_test_id == t.id)):
            ms = [m for m in rows if m.post_id == p.id]
            vals = {"videos": 1, "genuine_visits": sum(m.page_visits for m in ms),
                    "add_to_carts": sum(m.add_to_carts for m in ms), "checkouts": sum(m.checkouts for m in ms),
                    "purchases": sum(m.purchases for m in ms),
                    "supported": int(p.hypothesis_result == "supported"),
                    "not_supported": int(p.hypothesis_result == "not_supported")}
            for g in groups:
                label = getattr(p, g) or "(not recorded)"
                if g == "hypothesis_key":
                    label = f"test {t.id}: {label}"
                d = groups[g].setdefault(label, {k: 0 for k in vals})
                for k, v in vals.items():
                    d[k] += v
    out = {}
    for g, d in groups.items():
        rows = [{"value": k, **v, "atc_rate_pct": round(v["add_to_carts"] / v["genuine_visits"] * 100, 1)
                 if v["genuine_visits"] else None,
                 "evidence": "weak (small numbers)" if v["genuine_visits"] < 100 else "moderate"}
                for k, v in d.items()]
        out[g] = sorted(rows, key=lambda r: (r["purchases"], r["checkouts"], r["add_to_carts"],
                                             r["genuine_visits"]), reverse=True)
    return {"ranked_by": "purchases > checkouts > add-to-carts > genuine visits (views never rank)", **out}
