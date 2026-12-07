"""Content-generation budget: $100 MAXIMUM (not permission). Purchases of credits/subscriptions go through
the approval queue as `content.purchase`; usage of purchased credits is reported by the content system."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, ledger
from app.models import ContentPost, ContentUsage, OrganicTest
from app.testing.rules import RULES


class ContentBudgetError(Exception):
    pass


def record_usage(db: Session, *, tool: str, cost_cents: int, videos_generated: int, actor: str,
                 organic_test_id: int | None = None, note: str = "") -> ContentUsage:
    if cost_cents < 0 or videos_generated < 0:
        raise ContentBudgetError("values cannot be negative")
    if not tool.strip():
        raise ContentBudgetError("name the tool used")
    if organic_test_id is not None and db.get(OrganicTest, organic_test_id) is None:
        raise ContentBudgetError("unknown organic test")
    u = ContentUsage(tool=tool, cost_cents=cost_cents, videos_generated=videos_generated, reported_by=actor,
                     organic_test_id=organic_test_id, note=note)
    db.add(u)
    db.flush()
    s = summary(db)
    audit.record(db, actor, "content.usage", "recorded", cost_cents=cost_cents, videos=videos_generated)
    if s["usage_cents"] > s["purchased_cents"]:
        from app.customers.complaints import notify
        notify(db, "critical", "Content usage exceeds approved purchases",
               f"Reported usage ${s['usage_cents']/100:.2f} > approved & purchased ${s['purchased_cents']/100:.2f}. "
               "Something was bought without approval, or usage is misreported.", "/finance")
        audit.record(db, "system", "content.usage_exceeds_purchases", "warning", **s)
    db.commit()
    return u


def summary(db: Session) -> dict:
    usage = int(db.scalar(select(func.coalesce(func.sum(ContentUsage.cost_cents), 0))))
    videos = int(db.scalar(select(func.coalesce(func.sum(ContentUsage.videos_generated), 0))))
    published = int(db.scalar(select(func.count(ContentPost.id)).where(ContentPost.is_original.is_(True))))
    committed_or_spent = ledger.category_total_cents(db, "content")
    from app.models import LedgerEntry
    purchased = int(db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
        LedgerEntry.category == "content", LedgerEntry.status == "confirmed",
        LedgerEntry.is_simulated.is_(False))))
    return {
        "cap_cents": RULES.content_budget_cap_cents,
        "approved_cents": committed_or_spent,          # approved (reserved) + purchased
        "purchased_cents": purchased,
        "remaining_cap_cents": RULES.content_budget_cap_cents - committed_or_spent,
        "usage_cents": usage,
        "videos_generated": videos,
        "published_creatives": published,
        "cost_per_video_cents": round(usage / videos) if videos else None,
        "cost_per_published_cents": round(usage / published) if published else None,
    }
