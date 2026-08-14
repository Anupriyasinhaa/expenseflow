"""Tests for the expense submit/convert/approve-or-reject flow."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_expenseflow.db")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import routes
from app.db import Base, get_db
from app.main import app

TEST_DATABASE_URL = "sqlite:///./test_expenseflow.db"
engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def override_get_db():
    """Yield a session bound to the test database instead of the app's default one."""
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def _fresh_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def _stub_fx_rate(monkeypatch):
    async def fake_rate(currency: str) -> float:
        return 1.0 if currency.upper() == "INR" else 83.0

    monkeypatch.setattr(routes, "get_exchange_rate", fake_rate)


client = TestClient(app)


def test_submit_expense_converts_to_base_currency():
    response = client.post(
        "/expenses/",
        json={
            "description": "Taxi",
            "amount_minor": 1000,
            "currency": "USD",
            "category": "Travel",
            "submitted_by": "alice",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["amount_base_minor"] == 83000
    assert body["base_currency"] == "INR"
    assert body["status"] == "pending"


def test_approve_pending_expense():
    created = client.post(
        "/expenses/",
        json={
            "description": "Lunch",
            "amount_minor": 500,
            "currency": "INR",
            "category": "Meals",
            "submitted_by": "alice",
        },
    ).json()

    response = client.post(f"/expenses/{created['id']}/approve", json={"approved_by": "manager"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["approved_by"] == "manager"


def test_reject_pending_expense():
    created = client.post(
        "/expenses/",
        json={
            "description": "Hotel",
            "amount_minor": 20000,
            "currency": "INR",
            "category": "Travel",
            "submitted_by": "bob",
        },
    ).json()

    response = client.post(
        f"/expenses/{created['id']}/reject", json={"rejection_reason": "Missing receipt"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["rejection_reason"] == "Missing receipt"


def test_cannot_decide_an_already_decided_expense():
    created = client.post(
        "/expenses/",
        json={
            "description": "Snacks",
            "amount_minor": 200,
            "currency": "INR",
            "category": "Meals",
            "submitted_by": "carol",
        },
    ).json()
    client.post(f"/expenses/{created['id']}/approve", json={"approved_by": "manager"})

    response = client.post(f"/expenses/{created['id']}/approve", json={"approved_by": "manager"})

    assert response.status_code == 409


def test_get_missing_expense_returns_404():
    response = client.get("/expenses/9999")

    assert response.status_code == 404
