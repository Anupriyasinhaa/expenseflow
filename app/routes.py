"""API routes: submit, list, view, approve, and reject expenses."""
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.insights import generate_insight
from app.models import Expense, ExpenseStatus
from app.schemas import ExpenseApprove, ExpenseCreate, ExpenseOut, ExpenseReject

router = APIRouter(prefix="/expenses", tags=["expenses"])

FX_API_URL = os.getenv("FX_API_URL", "https://api.frankfurter.app/latest")
BASE_CURRENCY = "INR"


async def get_exchange_rate(currency: str) -> float:
    """Look up the rate to convert one unit of `currency` into the base currency (INR)."""
    currency = currency.upper()
    if currency == BASE_CURRENCY:
        return 1.0
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(FX_API_URL, params={"from": currency, "to": BASE_CURRENCY})
        response.raise_for_status()
        rates = response.json()["rates"]
    try:
        return rates[BASE_CURRENCY]
    except KeyError as exc:
        raise HTTPException(status_code=502, detail=f"No {BASE_CURRENCY} rate available for {currency}") from exc


@router.post("/", response_model=ExpenseOut, status_code=201)
async def submit_expense(payload: ExpenseCreate, db: Session = Depends(get_db)) -> Expense:
    """Submit a new expense, converting its amount into the base currency."""
    rate = await get_exchange_rate(payload.currency)
    expense = Expense(
        description=payload.description,
        amount_minor=payload.amount_minor,
        currency=payload.currency.upper(),
        category=payload.category,
        submitted_by=payload.submitted_by,
        amount_base_minor=round(payload.amount_minor * rate),
        base_currency=BASE_CURRENCY,
        fx_rate=rate,
        status=ExpenseStatus.PENDING,
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)
    return expense


@router.get("/", response_model=list[ExpenseOut])
def list_expenses(
    status: ExpenseStatus | None = Query(default=None),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Expense]:
    """List expenses, optionally filtered by status and/or category."""
    query = db.query(Expense)
    if status is not None:
        query = query.filter(Expense.status == status)
    if category is not None:
        query = query.filter(Expense.category == category)
    return query.order_by(Expense.id).all()


@router.get("/{expense_id}", response_model=ExpenseOut)
def get_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Fetch a single expense by id."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return expense


def _transition(expense_id: int, db: Session, new_status: ExpenseStatus, **fields: str) -> Expense:
    """Move a pending expense to an approved or rejected state, setting any extra fields."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if expense.status != ExpenseStatus.PENDING:
        raise HTTPException(status_code=409, detail=f"Expense is already {expense.status.value}")
    for name, value in fields.items():
        setattr(expense, name, value)
    expense.status = new_status
    db.commit()
    db.refresh(expense)
    return expense


@router.post("/{expense_id}/approve", response_model=ExpenseOut)
def approve_expense(expense_id: int, payload: ExpenseApprove, db: Session = Depends(get_db)) -> Expense:
    """Approve a pending expense, recording who approved it."""
    return _transition(expense_id, db, ExpenseStatus.APPROVED, approved_by=payload.approved_by)


@router.post("/{expense_id}/reject", response_model=ExpenseOut)
def reject_expense(expense_id: int, payload: ExpenseReject, db: Session = Depends(get_db)) -> Expense:
    """Reject a pending expense, recording the reason for rejection."""
    return _transition(expense_id, db, ExpenseStatus.REJECTED, rejection_reason=payload.rejection_reason)


@router.get("/reports/insights")
def get_insights(db: Session = Depends(get_db)) -> dict[str, str]:
    """Generate natural-language spending insights across all expenses."""
    expenses = db.query(Expense).all()
    expense_dicts = [ExpenseOut.model_validate(expense).model_dump() for expense in expenses]
    return {"insight": generate_insight(expense_dicts)}
