"""Creative research -> hypotheses -> videos -> learning (owner rules 2026-12-07). SIMULATED data only."""
import pytest

from app.models import Product, ProductScore
from app.organic import creative
from app.organic import service as org
from tests.conftest import DISCLOSURES, approve_supplier, hyp, research_items, strategy_hypotheses

POST = dict(platforms=["tiktok"], media_source="supplier_footage", license_ref="CJ media permission",
            footage_accuracy_checked=True)


@pytest.fixture
def t(db):
    p = Product(name="Under-sink organizer", category="Home organization")
    db.add(p)
    db.flush()
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=0.7, breakdown={},
                        knockouts=[], inputs={}))
    db.commit()
    approve_supplier(db, p)
    return org.start(db, p)


def test_no_video_before_research_and_strategy(db, t):
    with pytest.raises(org.OrganicError, match="research brief"):
        org.add_post(db, t.id, hook="Pipes in the way?", **hyp(), **POST)
    creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    with pytest.raises(org.OrganicError, match="strategy"):
        org.add_post(db, t.id, hook="Pipes in the way?", **hyp(), **POST)
    creative.submit_strategy(db, t.id, strategy_hypotheses(), "agent:content")
    assert org.add_post(db, t.id, hook="Pipes in the way?", **hyp(), **POST).hypothesis_key == "pipes"


@pytest.mark.parametrize("mutate,msg", [
    (lambda it: it[:-1], "positioning: 2 items"),
    (lambda it: [x for x in it if x["kind"] != "objection"] + [dict(it[-1], kind="customer_segment")], "objection"),
    (lambda it: [dict(x, source_url="") if x["section"] == "competitor_content" else x for x in it], "source URL"),
    (lambda it: [dict(it[0], source_type="ai_summary")] + it[1:], "not a source"),
    (lambda it: [dict(x, source_url="https://same.test") if x["section"] == "competitor_content" else x
                 for x in it], "distinct sources"),
    (lambda it: [x for x in it if x["kind"] != "negative_review"] + [dict(it[4], kind="problem_statement")],
     "negative reviews"),
    (lambda it: it[:-1] + [dict(it[-1], derived_from=[])], "derived from"),
    (lambda it: [dict(it[0], accessed_on="2099-01-01")] + it[1:], "future"),
])
def test_research_must_be_sourced_and_complete(db, t, mutate, msg):
    with pytest.raises(creative.CreativeError, match=msg):
        creative.submit_research(db, t.id, mutate(research_items()), "agent:content", DISCLOSURES)


@pytest.mark.parametrize("mutate,msg", [
    (lambda it: [dict(it[0], collection_method="scraper")] + it[1:], "never allowed"),
    (lambda it: [dict(it[0], collection_method="headless browser automation")] + it[1:], "never allowed"),
    (lambda it: [dict(it[0], collection_method="")] + it[1:], "collection_method must be"),
    (lambda it: [dict(it[0], collection_method="licensed_tool")] + it[1:], "name the licensed tool"),
    (lambda it: [dict(it[3], platform="")] + it[1:], "platform"),
    (lambda it: [dict(it[3], product_or_category="")] + it[1:], "product or category"),
])
def test_research_records_how_each_observation_was_collected(db, t, mutate, msg):
    with pytest.raises(creative.CreativeError, match=msg):
        creative.submit_research(db, t.id, mutate(research_items()), "agent:content", DISCLOSURES)


def test_competitor_comments_optional_but_their_absence_must_be_disclosed(db, t):
    with pytest.raises(creative.CreativeError, match="disclose"):
        creative.submit_research(db, t.id, research_items(), "agent:content")
    with pytest.raises(creative.CreativeError, match="15\\+ chars"):
        creative.submit_research(db, t.id, research_items(), "agent:content",
                                 [{"source": "competitor_comment", "reason": "n/a"}])
    r = creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    assert creative.missing_sources(r)[0]["source"] == "competitor_comment"
    # alternative evidence kinds are accepted; with real (legitimately collected) comments no disclosure is needed
    items = research_items()
    items[5] = dict(items[5], kind="competitor_comment", collection_method="official_api", platform="youtube")
    items.append(dict(items[4], kind="forum_post", platform="reddit"))
    items.append(dict(items[4], kind="listing_question", platform="retailer site"))
    r2 = creative.submit_research(db, t.id, items, "agent:content")
    assert r2.disclosures == [] and r2.items[5]["collection_method"] == "official_api"
    lic = [dict(items[0], collection_method="licensed_tool", tool_name="Example Social Listening (SIMULATED)")]
    assert creative.submit_research(db, t.id, lic + items[1:], "agent:content").items[0]["tool_name"]


def test_strategy_needs_distinct_angles_grounded_in_research(db, t):
    with pytest.raises(creative.CreativeError, match="research brief first"):
        creative.submit_strategy(db, t.id, strategy_hypotheses(), "agent:content")
    creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    hs = strategy_hypotheses()
    with pytest.raises(creative.CreativeError, match="3 distinct angles"):
        creative.submit_strategy(db, t.id, hs[:3], "agent:content")
    with pytest.raises(creative.CreativeError, match="research items"):
        creative.submit_strategy(db, t.id, [dict(hs[0], evidence=[])] + hs[1:], "agent:content")
    with pytest.raises(creative.CreativeError, match="research items"):
        creative.submit_strategy(db, t.id, [dict(hs[0], evidence=[99])] + hs[1:], "agent:content")
    with pytest.raises(creative.CreativeError, match="hypothesis"):
        creative.submit_strategy(db, t.id, [dict(hs[0], hypothesis="short")] + hs[1:], "agent:content")


def test_new_research_requires_a_new_strategy(db, t):
    creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    creative.submit_strategy(db, t.id, strategy_hypotheses(), "agent:content")
    creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    assert not creative.readiness(db, t.id)["ready"]


@pytest.fixture
def ready(db, t):
    creative.submit_research(db, t.id, research_items(), "agent:content", DISCLOSURES)
    creative.submit_strategy(db, t.id, strategy_hypotheses(), "agent:content")
    return t


def test_every_video_records_its_hypothesis(db, ready):
    t = ready
    with pytest.raises(org.OrganicError, match="hypothesis_key"):
        org.add_post(db, t.id, hook="Pipes?", **dict(hyp(), hypothesis_key="nope"), **POST)
    with pytest.raises(org.OrganicError, match="does not match"):
        org.add_post(db, t.id, hook="Pipes?", **dict(hyp(), angle="curiosity"), **POST)
    with pytest.raises(org.OrganicError, match="target audience"):
        org.add_post(db, t.id, hook="Pipes?", **dict(hyp(), target_audience=""), **POST)
    p = org.add_post(db, t.id, hook="Pipes in the way?", **hyp("objection"), **POST)
    assert (p.angle, p.intended_emotion, p.call_to_action) == ("objection_handling", "relief",
                                                               "tap the link to see sizes")


def test_competitor_hooks_are_not_copied(db, ready):
    with pytest.raises(org.OrganicError, match="competitor hook"):
        org.add_post(db, ready.id, hook="Stop living with a messy sink cabinet!", **hyp(), **POST)
    org.add_post(db, ready.id, hook="The pipe problem no organizer ad shows you", **hyp(), **POST)


def test_results_compared_with_hypothesis_and_small_data_stays_inconclusive(db, ready):
    t = ready
    p = org.add_post(db, t.id, hook="Pipes in the way?", **hyp(), **POST)
    org.record_metrics(db, t.id, "tiktok", {"views": 5000, "raw_sessions": 12, "add_to_carts": 1}, "Shopify",
                       post_id=p.id)
    with pytest.raises(creative.CreativeError, match="inconclusive"):
        creative.review_post(db, p.id, "supported", "12 visits, 1 ATC - looks promising", "agent:content")
    creative.review_post(db, p.id, "inconclusive", "12 genuine visits, 1 ATC: too little data to judge", "agent:content")
    org.record_metrics(db, t.id, "tiktok", {"views": 9000, "raw_sessions": 60, "add_to_carts": 4, "checkouts": 2},
                       "Shopify", post_id=p.id)
    creative.review_post(db, p.id, "supported", "60 visits, 4 ATC, 2 checkouts: pipe objection resonates",
                         "agent:content")
    assert p.hypothesis_result == "supported"


def test_learning_ranks_by_buyers_not_views_across_tests(db, ready):
    t = ready
    a = org.add_post(db, t.id, hook="Pipes in the way?", **hyp("pipes"), **POST)
    b = org.add_post(db, t.id, hook="Every renter knows this cabinet", **hyp("frustration"), **POST)
    org.record_metrics(db, t.id, "tiktok", {"views": 90000, "raw_sessions": 150}, "Shopify", post_id=a.id)
    org.record_metrics(db, t.id, "tiktok", {"views": 2000, "raw_sessions": 40, "checkouts": 1, "purchases": 1},
                       "Shopify", post_id=b.id)
    rep = creative.learning(db)
    assert rep["angle"][0]["value"] == "common_frustration"
    assert rep["angle"][0]["evidence"].startswith("weak")              # 40 visits: labelled, not hidden
    assert rep["intended_emotion"][0]["genuine_visits"] == 190
