"""Database engine and session management."""
import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./expenseflow.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """Base class for all ORM models."""


def get_db() -> Generator[Session, None, None]:
    """Yield a database session for a single request, closing it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables that don't exist yet, and add columns introduced since."""
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Add columns to the expenses table added after it was first created.

    SQLAlchemy's create_all() only creates missing tables, not missing columns on
    existing ones, so a pre-existing expenseflow.db needs these added in place.
    """
    inspector = inspect(engine)
    if "expenses" not in inspector.get_table_names():
        return
    existing_columns = {column["name"] for column in inspector.get_columns("expenses")}
    new_columns = {
        "approved_by": "VARCHAR(255)",
        "rejection_reason": "VARCHAR(255)",
    }
    with engine.begin() as connection:
        for name, sql_type in new_columns.items():
            if name not in existing_columns:
                connection.execute(text(f"ALTER TABLE expenses ADD COLUMN {name} {sql_type}"))
