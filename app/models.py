"""Persistent records. Money is always stored as integer USD cents."""
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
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
    test: Mapped[OrganicTest] = relationship(back_populates="posts")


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
