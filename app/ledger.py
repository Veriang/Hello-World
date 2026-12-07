"""Budget and cash tracking.

available = budget cap - confirmed expenses - committed (approved, not yet spent)
Revenue is deliberately NOT added to 'available': sales revenue is not money we can spend
until it is paid out, net of refunds and fees. Pending payouts are reported separately.
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import Approval, LedgerEntry, SettingKV

BUDGET_KEY = "budget_cap_cents"


def budget_cap_cents(db: Session) -> int:
    row = db.get(SettingKV, BUDGET_KEY)
    return int(row.value["cents"]) if row else get_settings().budget_cap_cents


def set_budget_cap(db: Session, cents: int, note: str) -> None:
    """Owner-only. Raising the cap is an explicit owner decision and is audited."""
    old = budget_cap_cents(db)
    row = db.get(SettingKV, BUDGET_KEY)
    if row:
        row.value = {"cents": cents}
    else:
        db.add(SettingKV(key=BUDGET_KEY, value={"cents": cents}))
    audit.record(db, "owner", "budget.cap_changed", "recorded", old=old, new=cents, note=note)
    db.commit()


def _sum(db: Session, kind: str, status: str, include_simulated: bool = False) -> int:
    q = select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
        LedgerEntry.kind == kind, LedgerEntry.status == status)
    if not include_simulated:
        q = q.where(LedgerEntry.is_simulated.is_(False))
    return int(db.scalar(q))


def summary(db: Session) -> dict:
    cap = budget_cap_cents(db)
    spent = _sum(db, "expense", "confirmed")
    committed = _sum(db, "expense", "committed")
    revenue_confirmed = _sum(db, "revenue", "confirmed")
    refunds = _sum(db, "refund", "confirmed") + _sum(db, "chargeback", "confirmed")
    pending_payout = _sum(db, "revenue", "pending_payout")
    return {
        "budget_cap": cap,
        "spent": spent,
        "committed": committed,
        "available": cap - spent - committed,
        "revenue_confirmed": revenue_confirmed,
        "refunds_and_chargebacks": refunds,
        "pending_payouts": pending_payout,
        "net_profit_confirmed": revenue_confirmed - refunds - spent,
    }


def available_cents(db: Session) -> int:
    return summary(db)["available"]


def commit_for_approval(db: Session, appr: Approval, category: str) -> LedgerEntry:
    e = LedgerEntry(kind="expense", category=category, amount_cents=appr.amount_cents,
                    status="committed", description=f"Approved: {appr.action} #{appr.id}",
                    approval_id=appr.id)
    db.add(e)
    db.flush()
    return e


def confirm_commitment(db: Session, appr: Approval) -> None:
    e = db.scalar(select(LedgerEntry).where(LedgerEntry.approval_id == appr.id,
                                            LedgerEntry.status == "committed"))
    if e is None:
        raise RuntimeError(f"no committed ledger entry for approval {appr.id}")
    e.status = "confirmed"


def release_commitment(db: Session, appr: Approval, note: str) -> None:
    """Owner cancels an approved-but-unexecuted spend; money returns to available."""
    e = db.scalar(select(LedgerEntry).where(LedgerEntry.approval_id == appr.id,
                                            LedgerEntry.status == "committed"))
    if e:
        db.delete(e)
    appr.status = "rejected"
    appr.decision_note = (appr.decision_note + " | cancelled: " + note).strip(" |")
    audit.record(db, "owner", "approval.cancelled", "recorded", approval_id=appr.id, note=note)
    db.commit()


def ads_test_total_cents(db: Session) -> int:
    """Experimental ad money reserved or spent (committed + confirmed)."""
    q = select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
        LedgerEntry.category == "ads_test", LedgerEntry.kind == "expense",
        LedgerEntry.status.in_(("committed", "confirmed")), LedgerEntry.is_simulated.is_(False))
    return int(db.scalar(q))


def settle_commitment(db: Session, appr: Approval, actual_cents: int) -> None:
    """End of an accruing spend (ad test): confirm the real amount, release the unused rest."""
    e = db.scalar(select(LedgerEntry).where(LedgerEntry.approval_id == appr.id,
                                            LedgerEntry.status == "committed"))
    if e is None:
        raise RuntimeError(f"no committed ledger entry for approval {appr.id}")
    reserved = e.amount_cents
    e.amount_cents = actual_cents
    e.status = "confirmed"
    e.description += f" | settled ${actual_cents/100:.2f} of ${reserved/100:.2f} reserved"
    audit.record(db, "system", "ledger.settled", "recorded", approval_id=appr.id,
                 reserved_cents=reserved, actual_cents=actual_cents,
                 overspend=actual_cents > reserved)


def category_total_cents(db: Session, category: str) -> int:
    q = select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
        LedgerEntry.category == category, LedgerEntry.kind == "expense",
        LedgerEntry.status.in_(("committed", "confirmed")), LedgerEntry.is_simulated.is_(False))
    return int(db.scalar(q))
