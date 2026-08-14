# ExpenseFlow Architecture

PoC expense submission and approval API. One journey: submit an expense, convert it to the base currency (INR), approve or reject it.

## Schema — `expenses` table

| Column | Type | Why it exists |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY` | Surrogate key; SQLite `INTEGER PRIMARY KEY` is the rowid alias, so lookups by id are free. |
| `description` | `VARCHAR(255) NOT NULL` | Human-readable label for the expense. Length-capped to keep rows small and bound worst-case payload size. |
| `amount_minor` | `INTEGER NOT NULL` | The amount as submitted, in the *original* currency's minor units (paise/cents). Integer, per the "never float for money" rule — avoids binary-float rounding on the raw submitted value. |
| `currency` | `CHAR(3) NOT NULL` | ISO 4217 code of the submitted amount. Kept alongside `amount_minor` so the original submission is reconstructable without re-deriving it from the converted value. |
| `category` | `VARCHAR(64) NOT NULL` | Free-text expense category (e.g. "Travel", "Meals"). Filterable via `GET /expenses/`. |
| `submitted_by` | `VARCHAR(255) NOT NULL` | Identifier of the submitter. |
| `amount_base_minor` | `INTEGER NOT NULL` | `amount_minor` converted to INR minor units at submission time. This is the canonical figure approvers act on — everything downstream (approval, reporting) reads this column, not `amount_minor`. |
| `base_currency` | `CHAR(3) NOT NULL DEFAULT 'INR'` | Records which base currency was actually used for *this* row's conversion. Redundant while the base is always INR, but it's what makes old rows unambiguous if the base currency policy ever changes. |
| `fx_rate` | `REAL NOT NULL` | The rate applied at submission time, kept for audit/reproducibility (so `amount_base_minor` can be verified later without calling the FX API again). Stored as `REAL` for display/audit purposes only — see Edge Case 3, the arithmetic that produces `amount_base_minor` does not rely on float precision. |
| `status` | `VARCHAR(8) NOT NULL DEFAULT 'pending'` (backed by `ExpenseStatus` enum: pending/approved/rejected) | Lifecycle state. Stored as a string enum rather than a boolean so a third state (rejected) doesn't require a schema change, and so the value is self-describing in raw SQL. |
| `created_at` | `DATETIME NOT NULL DEFAULT now (UTC)` | Submission timestamp; supports ordering/auditing. |
| `updated_at` | `DATETIME NOT NULL DEFAULT now, ON UPDATE now (UTC)` | Tracks when the pending→approved/rejected decision was made (the only field that mutates after creation). |

No index on `status` or `category` for now — the PoC has no volume that needs one yet. Add one if/when an approver queue's filtered query gets slow.

## Endpoints

All under prefix `/expenses`.

| Method | Path | Request body / params | Response |
|---|---|---|---|
| `POST` | `/expenses/` | `ExpenseCreate`: `{description: str (1-255 chars), amount_minor: int (>0), currency: str (3 chars), category: str (1-64 chars), submitted_by: str (1-255 chars)}` | `201`, `ExpenseOut` (full row, `status="pending"`) |
| `GET` | `/expenses/` | optional query params `status`, `category` | `200`, `list[ExpenseOut]`, filtered rows ordered by id |
| `GET` | `/expenses/{expense_id}` | — | `200`, `ExpenseOut`; `404` if id doesn't exist |
| `POST` | `/expenses/{expense_id}/approve` | — | `200`, `ExpenseOut` with `status="approved"`; `404` if missing; `409` if not currently pending |
| `POST` | `/expenses/{expense_id}/reject` | — | `200`, `ExpenseOut` with `status="rejected"`; `404` if missing; `409` if not currently pending |

`ExpenseOut` (shared response shape): `id, description, amount_minor, currency, category, submitted_by, amount_base_minor, base_currency, fx_rate, status, created_at, updated_at`.

No pagination on `GET /expenses/` — not in the brief, and the PoC has no volume that needs it yet.

## File layout

| File | Contents |
|---|---|
| `app/main.py` | FastAPI app instance, lifespan hook that calls `init_db()` on startup, mounts the router. Nothing route- or model-specific lives here. |
| `app/db.py` | Engine/session setup: `DATABASE_URL` (env-driven via `python-dotenv`), `SessionLocal`, the `Base` declarative class, `get_db()` dependency, `init_db()`. The only file that knows about the SQLite connection string. |
| `app/models.py` | SQLAlchemy ORM: `ExpenseStatus` enum and the `Expense` table model. No request/response concerns here. |
| `app/schemas.py` | Pydantic v2 models: `ExpenseCreate` (input, validated) and `ExpenseOut` (output, `from_attributes=True` so it maps straight off the ORM object). |
| `app/routes.py` | The `/expenses` router: FX lookup (`get_exchange_rate`, httpx call to `FX_API_URL`), and the five handlers above. This is the only file that talks to the external FX API. |
| `tests/test_expenses.py` | `TestClient`-driven tests against an isolated SQLite file, with `get_db` overridden and `get_exchange_rate` monkeypatched so tests don't hit the network. Covers: conversion on submit, approve, reject, double-decision → 409, missing id → 404. |

## Edge-case decisions

**1. Concurrent approve/reject race.**
The check-then-act pattern (read status, check pending, then `UPDATE` by id) allows two simultaneous decisions on the same expense to both pass the pending check before either commits — the second commit silently overwrites the first's status, and both requests would return `200` instead of the second getting `409`.
*Decision:* make the update conditional in the same statement — `UPDATE expenses SET status=? WHERE id=? AND status='pending'` — and check `rowcount`; if zero rows changed, raise `409`. Closes the check-then-act gap with no new dependencies.

**2. External FX API failure modes.**
`get_exchange_rate()` only catches a missing target rate (`KeyError`). Timeouts, DNS failures, or non-2xx responses raise uncaught `httpx.TimeoutException` / `httpx.RequestError` / `httpx.HTTPStatusError`, which surface as unhandled `500`s instead of a predictable error.
*Decision:* wrap the `httpx` call in `try/except httpx.HTTPError` and re-raise as `HTTPException(502, ...)`, consistent with the existing missing-rate handling.

**3. Float-based rate arithmetic.**
`amount_base_minor` is computed as `round(payload.amount_minor * rate)` with `rate` as a Python `float` from the JSON API response — binary floating-point error can make the result off by ±1 minor unit versus a decimal-exact calculation, in tension with the "never float for money" rule.
*Decision:* convert the rate via `Decimal(str(rate))` before multiplying, and round with `ROUND_HALF_UP` for a deterministic, auditable result. `fx_rate` stays a `REAL` column for display, since it's informational only — the persisted `amount_base_minor` is what must be exact.
