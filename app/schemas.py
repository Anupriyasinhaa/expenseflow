"""Pydantic request/response schemas."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import ExpenseStatus


class ExpenseCreate(BaseModel):
    """Payload to submit a new expense."""

    description: str = Field(min_length=1, max_length=255)
    amount_minor: int = Field(gt=0, description="Amount in minor units (e.g. cents) of `currency`.")
    currency: str = Field(min_length=3, max_length=3, description="ISO 4217 currency code, e.g. USD.")
    category: str = Field(min_length=1, max_length=64)
    submitted_by: str = Field(min_length=1, max_length=255)


class ExpenseApprove(BaseModel):
    """Payload to approve a pending expense."""

    approved_by: str = Field(min_length=1, max_length=255)


class ExpenseReject(BaseModel):
    """Payload to reject a pending expense."""

    rejection_reason: str = Field(min_length=1, max_length=255)


class ExpenseOut(BaseModel):
    """Expense as returned to clients."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    amount_minor: int
    currency: str
    category: str
    submitted_by: str
    amount_base_minor: int
    base_currency: str
    fx_rate: float
    status: ExpenseStatus
    approved_by: str | None
    rejection_reason: str | None
    created_at: datetime
    updated_at: datetime
