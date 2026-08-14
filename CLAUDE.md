# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ExpenseFlow is a small expense submission and approval API (PoC, not production). Core user journey: submit an expense, convert it to a base currency, approve or reject it.

Project status: only a venv and git repo exist so far — no `app/` code yet.

## Environment

- Virtual environment at `.venv/` (currently Python 3.10; the target/spec'd version is Python 3.12 — no 3.12 interpreter is installed on this machine yet, so re-create `.venv` with 3.12 before relying on 3.12-only syntax).
- Activate with `source .venv/bin/activate`.
- Installed dependencies (not yet pinned in a requirements file): `fastapi`, `uvicorn[standard]`, `sqlalchemy`, `httpx`, `python-dotenv`, `pytest`. `pydantic` v2 comes in transitively via `fastapi` and is the spec'd library for request/response schemas.

## Commands

- Run: `python -m uvicorn app.main:app --reload`
- Test: `python -m pytest -q`
- Run a single test: `python -m pytest path/to/test_file.py::test_name`

There is no requirements/pyproject file yet — if you add dependencies, persist them (e.g. `pip freeze > requirements.txt`), and tell the user first since new third-party deps require sign-off (see Constraints).

## Architecture

Intended layout (not yet created): `app/main.py`, `app/db.py`, `app/models.py`, `app/schemas.py`, `app/routes.py` — standard FastAPI split of entrypoint, DB session/engine, SQLAlchemy ORM models, pydantic schemas, and route handlers.

- Storage: SQLAlchemy ORM over SQLite (`expenseflow.db`), for the PoC only.
- FX conversion: an external rate lookup via `httpx`. Base currency is INR — all amounts are normalized to base on write.
- Money is always stored as integer minor units (paise/cents), never float.

## Constraints

- Do not add new third-party dependencies without asking first.
- Do not invent endpoints beyond what's specified in README.md.
- Do not edit `.venv`, `.git`, or `expenseflow.db` directly.
- Type hints on every function; docstrings on every endpoint.
- Secrets come from environment variables via `python-dotenv` — never hardcoded.
