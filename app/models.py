"""Persistent records. Money is always stored as integer USD cents."""
from datetime import UTC, date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def now() -> datetime:
    return datetime.now(UTC)


class AuditLog(Base):
    """Append-only record of every important action. Never updated or deleted by the app."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor: Mapped[str] = mapped_column(String(64))          # "owner" or "agent:<name>"
    action: Mapped[str] = mapped_column(String(64), index=True)
    outcome: Mapped[str] = mapped_column(String(32))        # allowed|pending_approval|denied|prohibited|...
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    requested_by: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    payload_hash: Mapped[str] = mapped_column(String(64))
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    # Required justification for anything that costs money (spec section 5)
    reason: Mapped[str] = mapped_column(Text, default="")
    expected_benefit: Mapped[str] = mapped_column(Text, default="")
    downside_risk: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected|executed
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LedgerEntry(Base):
    """Every dollar in or out. status separates estimates from reality."""
    __tablename__ = "ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(16))        # expense|revenue|refund|chargeback|payout
    category: Mapped[str] = mapped_column(String(32))    # infrastructure|domain|software|samples|marketing|reserve|product|...
    amount_cents: Mapped[int] = mapped_column(Integer)   # always positive; kind gives direction
    status: Mapped[str] = mapped_column(String(16))      # committed|confirmed|pending_payout
    description: Mapped[str] = mapped_column(Text, default="")
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id"), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(24), default="candidate")  # candidate|shortlisted|testing|rejected|winner|retired
    data_source: Mapped[str] = mapped_column(String(32), default="manual")  # manual|simulated|cj_api|...
    external_ref: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)  # e.g. cj:<pid>
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    suggested_price_cents: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    scores: Mapped[list["ProductScore"]] = relationship(back_populates="product", order_by="ProductScore.id.desc()")
    offers: Mapped[list["SupplierOffer"]] = relationship(back_populates="product")
    tests: Mapped[list["ProductTest"]] = relationship(back_populates="product")


class ProductScore(Base):
    """Every score is kept (never overwritten) so we can compare predictions to test results."""
    __tablename__ = "product_scores"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    scoring_version: Mapped[str] = mapped_column(String(16))
    total: Mapped[float] = mapped_column()
    confidence: Mapped[float] = mapped_column()
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    knockouts: Mapped[list] = mapped_column(JSON, default=list)
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    product: Mapped[Product] = relationship(back_populates="scores")


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    platform: Mapped[str] = mapped_column(String(32))  # cj|aliexpress|alibaba|us_fulfillment|other
    has_us_warehouse: Mapped[bool] = mapped_column(Boolean, default=False)
    reliability_notes: Mapped[str] = mapped_column(Text, default="")
    offers: Mapped[list["SupplierOffer"]] = relationship(back_populates="supplier")


class SupplierOffer(Base):
    __tablename__ = "supplier_offers"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    unit_cost_cents: Mapped[int] = mapped_column(Integer)
    shipping_to_us_cents: Mapped[int] = mapped_column(Integer)
    ship_days_min: Mapped[int] = mapped_column(Integer)
    ship_days_max: Mapped[int] = mapped_column(Integer)
    ships_from: Mapped[str] = mapped_column(String(8), default="CN")
    tracking: Mapped[bool] = mapped_column(Boolean, default=True)
    stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    product: Mapped[Product] = relationship(back_populates="offers")
    supplier: Mapped[Supplier] = relationship(back_populates="offers")


class ProductTest(Base):
    """Outcome of a real-market test. Feeds learning in the scoring model."""
    __tablename__ = "product_tests"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ad_spend_cents: Mapped[int] = mapped_column(Integer, default=0)
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    orders: Mapped[int] = mapped_column(Integer, default=0)
    revenue_cents: Mapped[int] = mapped_column(Integer, default=0)
    contribution_cents: Mapped[int] = mapped_column(Integer, default=0)
    # planned|pending_approval|approved|running|killed|inconclusive|scale_review|rejected
    verdict: Mapped[str] = mapped_column(String(16), default="planned")
    failure_reasons: Mapped[list] = mapped_column(JSON, default=list)
    # Frozen plan: the numbers and stop conditions agreed BEFORE any money was spent
    rules_version: Mapped[str] = mapped_column(String(32), default="")
    plan: Mapped[dict] = mapped_column(JSON, default=dict)
    plan_hash: Mapped[str] = mapped_column(String(64), default="")
    max_budget_cents: Mapped[int] = mapped_column(Integer, default=0)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id"), nullable=True)
    continuation_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    continuation_evidence: Mapped[str] = mapped_column(Text, default="")
    retest_justification: Mapped[str] = mapped_column(Text, default="")
    last_decision: Mapped[str] = mapped_column(String(24), default="")
    last_decision_reasons: Mapped[list] = mapped_column(JSON, default=list)
    product: Mapped[Product] = relationship(back_populates="tests")


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    agent: Mapped[str] = mapped_column(String(64), index=True)
    task: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|done|error
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    ai_cost_cents: Mapped[int] = mapped_column(Integer, default=0)


class SettingKV(Base):
    """Owner-controlled settings. Agents have no code path to write here."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OrganicTest(Base):
    __tablename__ = "organic_tests"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    rules_version: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    extended: Mapped[bool] = mapped_column(Boolean, default=False)
    extension_reason: Mapped[str] = mapped_column(Text, default="")
    extended_by: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|green|yellow|red|parked
    decision_reasons: Mapped[list] = mapped_column(JSON, default=list)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    diagnosis: Mapped[dict] = mapped_column(JSON, default=dict)
    page_review_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    page_review_notes: Mapped[str] = mapped_column(Text, default="")
    extension_approval_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_note: Mapped[str] = mapped_column(Text, default="")
    traffic_flag_open: Mapped[bool] = mapped_column(Boolean, default=False)
    traffic_flag_note: Mapped[str] = mapped_column(Text, default="")
    traffic_flag_resolved_share: Mapped[float | None] = mapped_column(Float, nullable=True)  # re-flag only if share rises
    product: Mapped[Product] = relationship()
    posts: Mapped[list["ContentPost"]] = relationship(back_populates="test", order_by="ContentPost.id")
    metrics: Mapped[list["OrganicMetric"]] = relationship(back_populates="test", order_by="OrganicMetric.id")


class ContentPost(Base):
    __tablename__ = "content_posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    organic_test_id: Mapped[int] = mapped_column(ForeignKey("organic_tests.id"), index=True)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    platforms: Mapped[list] = mapped_column(JSON, default=list)   # same video cross-posted = 1 original piece
    hook: Mapped[str] = mapped_column(Text)
    angle: Mapped[str] = mapped_column(String(64))                # problem|demo|before_after|story|comparison|...
    url: Mapped[str] = mapped_column(Text, default="")
    is_original: Mapped[bool] = mapped_column(Boolean, default=True)
    creative_code: Mapped[str] = mapped_column(String(32), default="")   # used as utm_content
    media_source: Mapped[str] = mapped_column(String(24), default="")    # supplier_footage|licensed_stock|ai_generated|mixed
    license_ref: Mapped[str] = mapped_column(Text, default="")           # proof we may use the media
    depicts_product: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_label_applied: Mapped[bool] = mapped_column(Boolean, default=False)
    produced_by: Mapped[str] = mapped_column(String(64), default="")
    footage_accuracy_checked: Mapped[bool] = mapped_column(Boolean, default=False)
    concept: Mapped[str] = mapped_column(Text, default="")   # story / problem / use case / emotional angle
    # creative hypothesis (owner 2026-12-07): every video tests a stated hypothesis from the strategy
    hypothesis_key: Mapped[str] = mapped_column(String(48), default="")
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    target_audience: Mapped[str] = mapped_column(Text, default="")
    intended_emotion: Mapped[str] = mapped_column(String(64), default="")
    call_to_action: Mapped[str] = mapped_column(Text, default="")
    hypothesis_result: Mapped[str] = mapped_column(String(16), default="")   # supported|not_supported|inconclusive
    result_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test: Mapped[OrganicTest] = relationship(back_populates="posts")


class CreativeResearch(Base):
    """Research brief done BEFORE the first video (competitors, customer language, use cases, positioning)."""
    __tablename__ = "creative_research"
    id: Mapped[int] = mapped_column(primary_key=True)
    organic_test_id: Mapped[int] = mapped_column(
        ForeignKey("organic_tests.id", name="fk_creative_research_organic_test_id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submitted_by: Mapped[str] = mapped_column(String(64))
    items: Mapped[list] = mapped_column(JSON, default=list)
    # sources that could not be accessed legitimately, with the reason (e.g. competitor comments)
    disclosures: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class CreativeStrategy(Base):
    """Distinct content angles, each a hypothesis grounded in research items."""
    __tablename__ = "creative_strategies"
    id: Mapped[int] = mapped_column(primary_key=True)
    organic_test_id: Mapped[int] = mapped_column(
        ForeignKey("organic_tests.id", name="fk_creative_strategies_organic_test_id"), index=True)
    research_id: Mapped[int] = mapped_column(
        ForeignKey("creative_research.id", name="fk_creative_strategies_research_id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submitted_by: Mapped[str] = mapped_column(String(64))
    hypotheses: Mapped[list] = mapped_column(JSON, default=list)


class OrganicMetric(Base):
    """Cumulative snapshot per platform. Organic traffic only (UTM-tagged links)."""
    __tablename__ = "organic_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    organic_test_id: Mapped[int] = mapped_column(ForeignKey("organic_tests.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    platform: Mapped[str] = mapped_column(String(16))
    post_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # creative; None = bio/other link
    views: Mapped[int] = mapped_column(Integer, default=0)
    link_clicks: Mapped[int] = mapped_column(Integer, default=0)
    raw_sessions: Mapped[int] = mapped_column(Integer, default=0)
    bot_sessions: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_sessions: Mapped[int] = mapped_column(Integer, default=0)
    internal_sessions: Mapped[int] = mapped_column(Integer, default=0)
    page_visits: Mapped[int] = mapped_column(Integer, default=0)          # derived: genuine unique visitors
    add_to_carts: Mapped[int] = mapped_column(Integer, default=0)
    checkouts: Mapped[int] = mapped_column(Integer, default=0)
    purchases: Mapped[int] = mapped_column(Integer, default=0)
    engagement: Mapped[int] = mapped_column(Integer, default=0)
    saves: Mapped[int] = mapped_column(Integer, default=0)
    source_note: Mapped[str] = mapped_column(Text, default="")    # e.g. "Shopify analytics, utm_medium=organic"
    test: Mapped[OrganicTest] = relationship(back_populates="metrics")


class SupplierAssessment(Base):
    """Supplier risk evidence for one product. Kept forever (history)."""
    __tablename__ = "supplier_assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    assessed_by: Mapped[str] = mapped_column(String(64))
    supplier_name: Mapped[str] = mapped_column(String(200))
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome: Mapped[str] = mapped_column(String(16))      # acceptable|insufficient|concerning
    points: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    exception_approval_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SupplierFinding(Base):
    """One piece of supplier evidence with its provenance. Assessments are built only from these."""
    __tablename__ = "supplier_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", name="fk_supplier_findings_product_id"),
                                            index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    recorded_by: Mapped[str] = mapped_column(String(64))
    supplier_name: Mapped[str] = mapped_column(String(200), default="")
    item: Mapped[str] = mapped_column(String(48))            # evidence item, see app/suppliers/evidence.py
    value: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(32))
    accessed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    excerpt: Mapped[str] = mapped_column(Text, default="")   # the exact evidence found
    scope: Mapped[str] = mapped_column(String(24))           # product|supplier|platform_general
    status: Mapped[str] = mapped_column(String(16))          # verified|inferred|unavailable|invalidated
    note: Mapped[str] = mapped_column(Text, default="")
    # owner spot-check: ''|passed|failed. A failed finding is kept but set to 'invalidated'.
    spot_check: Mapped[str] = mapped_column(String(8), default="", server_default="")
    spot_check_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    spot_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InvestigationFlag(Base):
    """A trend that needs a human look (not a pause). Resolved by the owner with a finding."""
    __tablename__ = "investigation_flags"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", name="fk_investigation_flags_product_id"),
                                            index=True)
    metric: Mapped[str] = mapped_column(String(32))          # refunds|chargebacks|not_as_described
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    events_at_open: Mapped[int] = mapped_column(Integer, default=0)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finding: Mapped[str] = mapped_column(Text, default="")


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    category: Mapped[str] = mapped_column(String(24))
    description: Mapped[str] = mapped_column(Text, default="")
    # where the original complaint and its evidence live (ticket id, email id, photo link) - kept for review
    source_ref: Mapped[str] = mapped_column(Text, default="", server_default="")
    recorded_by: Mapped[str] = mapped_column(String(64))


class Refund(Base):
    __tablename__ = "refunds"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    amount_cents: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")


class Chargeback(Base):
    __tablename__ = "chargebacks"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    amount_cents: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open")


class SalesState(Base):
    """Whether a product may take new orders. Pausing is automatic; resuming is owner-only."""
    __tablename__ = "sales_state"
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(16), default="")   # quality|safety
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resume_note: Mapped[str] = mapped_column(Text, default="")
    # Complaints the owner already reviewed when resuming; only NEW ones can trigger another pause
    ack_complaint_id: Mapped[int] = mapped_column(Integer, default=0)   # complaints <= this id were reviewed


class Notification(Base):
    """Owner alerts shown on the dashboard (email/push delivery can be added later)."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    level: Mapped[str] = mapped_column(String(16))      # info|warning|critical
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(200), default="")
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)


class ContentUsage(Base):
    """Consumption of already-purchased AI generation credits, reported by the content system."""
    __tablename__ = "content_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    organic_test_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tool: Mapped[str] = mapped_column(String(64))
    cost_cents: Mapped[int] = mapped_column(Integer)
    videos_generated: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    reported_by: Mapped[str] = mapped_column(String(64))


class AIUsage(Base):
    """One Claude API call: reserved at its MAXIMUM cost before the call, settled to the real cost after.
    Amounts in micro-USD (1e-6 $) so tiny calls are not rounded away; the ledger books whole cents, rounded up."""
    __tablename__ = "ai_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    month: Mapped[str] = mapped_column(String(7), index=True)        # UTC YYYY-MM
    actor: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(200), default="")
    model: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))                  # reserved|settled|refused
    estimate_micros: Mapped[int] = mapped_column(Integer, default=0)
    actual_micros: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ledger_id: Mapped[int | None] = mapped_column(ForeignKey("ledger.id", name="fk_ai_usage_ledger_id"),
                                                  nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
