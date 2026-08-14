"""SQLAlchemy ORM models."""
import enum
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ExpenseStatus(str, enum.Enum):
    """Lifecycle state of an expense."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Expense(Base):
    """An expense submitted by a user, normalised to the base currency (INR)."""

    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str] = mapped_column(String(255))
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    category: Mapped[str] = mapped_column(String(64))
    submitted_by: Mapped[str] = mapped_column(String(255))
    amount_base_minor: Mapped[int] = mapped_column(Integer)
    base_currency: Mapped[str] = mapped_column(String(3), default="INR")
    fx_rate: Mapped[float] = mapped_column()
    # values_callable stores the lowercase .value ("pending") instead of SQLAlchemy's
    # default .name ("PENDING"); create_constraint adds a CHECK so SQLite rejects any
    # other string, since Enum() alone doesn't generate one on non-native-enum dialects.
    status: Mapped[ExpenseStatus] = mapped_column(
        Enum(
            ExpenseStatus,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
            create_constraint=True,
            name="expense_status",
        ),
        default=ExpenseStatus.PENDING,
    )
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    rejection_reason: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
