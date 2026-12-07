import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["AUTO_MIGRATE"] = "false"
os.environ["BUDGET_CAP_CENTS"] = "50000"

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import hash_password  # noqa: E402

PW = "correct horse battery staple"
os.environ["OWNER_PASSWORD_HASH"] = hash_password(PW)

from app import db as dbmod  # noqa: E402
from app.db import Base  # noqa: E402


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    s = S()
    yield s
    s.close()


@pytest.fixture
def client(db):
    from app import auth
    auth._failures.clear()
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app()
    app.dependency_overrides[dbmod.get_db] = lambda: db
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner_client(client):
    r = client.post("/login", data={"password": PW}, follow_redirects=False)
    assert r.status_code == 303
    return client


GOOD_SUPPLIER = dict(supplier_name="Test supplier", rating=4.8, total_orders=2500, refund_policy="30-day refund",
                     return_policy="30-day returns", dispute_policy="platform dispute", months_selling_this_product=12,
                     product_reviews_count=120, reviews_analyzed=50, negative_quality_reviews=1,
                     response_rate_pct=95, on_time_fulfillment_pct=96, sources=["test fixture (SIMULATED)"])


def approve_supplier(db, product, **overrides):
    """Record an ACCEPTABLE supplier assessment (test data only)."""
    from datetime import UTC, datetime, timedelta

    from app.suppliers.risk import SupplierEvidence
    from app.suppliers.service import record_assessment
    today = datetime.now(UTC).date()
    ev = SupplierEvidence(**{**GOOD_SUPPLIER, "latest_review_date": today - timedelta(days=5), **overrides})
    return record_assessment(db, product, ev, "test", today)


def activate(db):
    from app.activation import REVIEW_ITEMS, set_active
    set_active(db, True, list(REVIEW_ITEMS), "test")
