# ExpenseFlow

A small expense submission and approval API (PoC, not production). One user journey: submit an
expense, convert it to a base currency (INR), and approve or reject it. A Streamlit front end and
an AI-generated spending-insights endpoint sit on top of that core flow.

## What it does

- **Submit** an expense in any currency; it's converted to INR at submission time using a live FX
  rate and stored alongside the original amount.
- **List** expenses, optionally filtered by `status` and/or `category`.
- **Approve or reject** a pending expense (each decision is final — a decided expense can't be
  re-decided).
- **Insights**: ask Claude for three bullet-point observations across all stored expenses.
- A Streamlit UI (`ui/app.py`) wraps all of the above for manual testing.

Money is always stored as integer minor units (paise/cents), never float.

## Stack

- Python (3.10 locally; 3.12 is the target/spec'd version — see `CLAUDE.md`)
- FastAPI + Uvicorn (ASGI server)
- SQLAlchemy ORM over SQLite (`expenseflow.db`)
- httpx for the external FX rate lookup ([frankfurter.app](https://www.frankfurter.app/)) and for
  the Streamlit UI's calls to the API
- pydantic v2 for request/response schemas
- Anthropic SDK for the `/expenses/reports/insights` endpoint
- Streamlit + pandas for the front end (`ui/app.py`)
- pytest for tests

All versions are pinned in `requirements.txt`.

## Setup (Windows)

```powershell
# from the project root, in PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If you're using `cmd.exe` instead of PowerShell, activate with `.venv\Scripts\activate.bat`. If
PowerShell blocks the activation script, run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first.

On macOS/Linux this is the usual `python3 -m venv .venv && source .venv/bin/activate`.

## Configure `.env`

Create a `.env` file in the project root (never commit it):

```
ANTHROPIC_API_KEY=sk-ant-...
```

| Variable | Required | Default | Used by |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | Yes, for insights | none | `app/insights.py` — without it, `GET /expenses/reports/insights` logs an error and returns a fallback message instead of failing the request. |
| `DATABASE_URL` | No | `sqlite:///./expenseflow.db` | `app/db.py` — SQLAlchemy connection string. |
| `FX_API_URL` | No | `https://api.frankfurter.app/latest` | `app/routes.py` — FX rate lookup endpoint (expects the frankfurter.app response shape: `{"rates": {"INR": ...}}`). |
| `API_BASE` | No | `http://127.0.0.1:8021` | `ui/app.py` — base URL the Streamlit UI calls. Set this if you run the API on a different host/port. |

## Run the server

```
python -m uvicorn app.main:app --reload
```

The Streamlit UI defaults to expecting the API at `http://127.0.0.1:8021`, so either run the API on
that port:

```
python -m uvicorn app.main:app --reload --port 8021
```

or set `API_BASE` in `.env` to match wherever you run it (e.g. the default `--port 8000`).

Tables are created automatically on startup (`app/main.py` lifespan hook calls `init_db()`); no
separate migration step is needed for this PoC.

## Run the Streamlit UI (optional)

With the API running, in a separate terminal:

```
streamlit run ui/app.py
```

This gives you forms to submit expenses, approve/reject by ID, a filterable table of all expenses,
and a button to generate insights.

## Run the tests

```
python -m pytest -q
```

Run a single test:

```
python -m pytest tests/test_expenses.py::test_approve_pending_expense
```

Tests run against an isolated SQLite file (`test_expenseflow.db`) and monkeypatch the FX rate
lookup, so they don't hit the network or the dev database.

## Endpoint reference

All endpoints are prefixed with `/expenses`.

### `POST /expenses/`

Submit a new expense. Converts `amount_minor` from `currency` into INR using the current FX rate.

Request body (`ExpenseCreate`):

| Field | Type | Constraints |
|---|---|---|
| `description` | string | 1–255 chars |
| `amount_minor` | integer | > 0; minor units (e.g. cents) of `currency` |
| `currency` | string | exactly 3 chars, ISO 4217 (e.g. `USD`) |
| `category` | string | 1–64 chars |
| `submitted_by` | string | 1–255 chars |

```
curl -X POST http://127.0.0.1:8021/expenses/ \
  -H "Content-Type: application/json" \
  -d '{"description":"Taxi","amount_minor":1000,"currency":"USD","category":"Travel","submitted_by":"alice"}'
```

- **201** — `ExpenseOut` with `status: "pending"`.
- **502** — the FX API has no INR rate for the given currency.

### `GET /expenses/`

List expenses, optionally filtered.

Query params (both optional): `status` (`pending` | `approved` | `rejected`), `category`.

- **200** — `list[ExpenseOut]`, ordered by `id`. Empty list if none match.

### `GET /expenses/{expense_id}`

Fetch a single expense.

- **200** — `ExpenseOut`.
- **404** — no expense with that id.

### `POST /expenses/{expense_id}/approve`

Approve a pending expense.

Request body (`ExpenseApprove`): `{"approved_by": "<name>"}` (1–255 chars).

- **200** — `ExpenseOut` with `status: "approved"` and `approved_by` set.
- **404** — no expense with that id.
- **409** — the expense is not currently `pending` (already approved/rejected).

### `POST /expenses/{expense_id}/reject`

Reject a pending expense.

Request body (`ExpenseReject`): `{"rejection_reason": "<reason>"}` (1–255 chars).

- **200** — `ExpenseOut` with `status: "rejected"` and `rejection_reason` set.
- **404** — no expense with that id.
- **409** — the expense is not currently `pending`.

### `GET /expenses/reports/insights`

Ask Claude for three short bullet insights across every stored expense (no filtering).

- **200** — `{"insight": "<markdown text>"}`. If `ANTHROPIC_API_KEY` is missing, or the Anthropic
  API returns a connection/API error, this still returns **200** with a fallback message
  (`"Insights are temporarily unavailable. Please try again later."`) rather than failing.

### `ExpenseOut` shape (shared response body)

```
id, description, amount_minor, currency, category, submitted_by,
amount_base_minor, base_currency, fx_rate, status,
approved_by, rejection_reason, created_at, updated_at
```

## Notes and constraints

- Do not edit `.venv`, `.git`, or `expenseflow.db` directly.
- Do not add new third-party dependencies without asking first; if you do add one, persist it with
  `pip freeze > requirements.txt`.
- See `docs/ARCHITECTURE.md` for the schema rationale and known edge cases (concurrent
  approve/reject races, FX API failure handling, float precision in rate arithmetic) that are
  documented but not yet all fixed in code.
