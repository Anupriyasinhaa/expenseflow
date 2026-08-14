# ExpenseFlow — Deployment Handoff

## What it does

ExpenseFlow is a small expense submission and approval API. One user journey: submit an expense in
any currency, it's converted to a base currency (INR) at submission time, and an approver later
approves or rejects it. A `/expenses/reports/insights` endpoint calls the Anthropic API to summarize
spending across all stored expenses in three bullet points. A Streamlit app (`ui/app.py`) provides a
manual-testing front end over the API.

**This is a PoC, not a production service.** There is no authentication, no authorization, no
rate limiting, no containerization, and no CI/CD pipeline in the repo. Treat everything below as
"what exists today," not "what's hardened."

## How it works

- **Runtime**: FastAPI app (`app/main.py`) served by Uvicorn. On startup, a `lifespan` hook calls
  `init_db()`, which creates the `expenses` table if missing and adds any columns introduced since
  (see `app/db.py::_add_missing_columns` — a hand-rolled, additive-only migration, not a real
  migration tool like Alembic).
- **Storage**: a single SQLite file, `expenseflow.db`, path controlled by `DATABASE_URL` (default
  `sqlite:///./expenseflow.db`). One file, one process — see "Concurrency" below.
- **Money**: stored as integer minor units (paise/cents), never float. See
  `docs/adr/0001-money-as-integer-minor-units.md` for why.
- **FX conversion**: on submit, `app/routes.py::get_exchange_rate` calls an external rate API
  (`FX_API_URL`, default `https://api.frankfurter.app/latest`) synchronously, in the request path.
  If that call is slow or down, `POST /expenses/` is slow or fails (502 on a missing rate; an
  unhandled exception on timeout/DNS/non-2xx — see "Known gaps" below). The rate used is persisted
  on the row (`fx_rate`) for audit purposes.
- **Insights**: `app/insights.py` calls the Anthropic API (`ANTHROPIC_API_KEY`, model
  `claude-sonnet-4-6`) with a text summary of all expenses. It fails soft: a missing key or any
  `anthropic.APIError`/`APIConnectionError` logs and returns a fixed fallback string with a normal
  `200`, so this endpoint never 500s on the caller.
- **Front end**: `ui/app.py` is a separate Streamlit process that talks to the API over HTTP,
  configured via `API_BASE` (default `http://127.0.0.1:8021` — note this does not match Uvicorn's
  own default port of 8000; the two must be pointed at each other explicitly, see README).

## What a deployment engineer needs to know

**Process model.** Two independent processes if you want the UI: the API (`uvicorn app.main:app`)
and Streamlit (`streamlit run ui/app.py`). Nothing manages either for you — no supervisor, no
Dockerfile, no systemd unit is checked in. You'll need to add your own process management.

**Secrets.** Everything sensitive comes from environment variables via `python-dotenv`
(`load_dotenv()` in `app/db.py` and `app/insights.py`). The only one in use today is
`ANTHROPIC_API_KEY`. There's no secrets-manager integration — whatever mechanism sets the process
environment (systemd `EnvironmentFile`, container env, etc.) is on you.

**Database.** SQLite is a single file with no separate server. It is not safe for multiple
concurrent writer processes — don't run more than one Uvicorn worker process against the same
`expenseflow.db` file, and don't put it on a networked filesystem. For anything beyond a demo,
plan to migrate `DATABASE_URL` to a real database; the SQLAlchemy layer doesn't hardcode SQLite
syntax except for `connect_args={"check_same_thread": False}` in `app/db.py`, which is
SQLite-specific and would need removing for another engine.

**Backups.** There is no backup mechanism. `expenseflow.db` is the entire durable state of the
system. If you deploy this, decide on a backup/snapshot policy for that one file before real data
goes in it.

**No auth.** Every endpoint, including approve/reject, is open to anyone who can reach the port.
If you expose this beyond localhost, put it behind something that adds authentication —
nothing in the app does.

**External dependencies at request time.** Two outbound calls happen synchronously inside request
handlers:
1. `POST /expenses/` → frankfurter.app (or whatever `FX_API_URL` points to). No retry, no circuit
   breaker, 10s timeout.
2. `GET /expenses/reports/insights` → Anthropic API. Fails soft (see above), but still blocks on
   the network round-trip.

If either upstream is unreachable from the deployment environment (e.g. an egress-restricted
network), the FX call will make expense submission fail outright, while the insights call will
silently degrade to the fallback message. Confirm outbound HTTPS is allowed to both before go-live.

**Known gaps** (see `docs/ARCHITECTURE.md` "Edge-case decisions" for full detail — these are
documented but **not yet fixed** in code):
- Concurrent approve/reject on the same expense can race (check-then-act, not atomic) — both
  requests could return `200` instead of the second getting `409`.
- FX lookup only catches a missing target-currency rate; timeouts/DNS failures/non-2xx responses
  from the FX API surface as unhandled `500`s, not a clean `502`.
- `amount_base_minor` is computed with a Python `float` FX rate, which can be off by ±1 minor unit
  from a decimal-exact calculation — in tension with the project's own "never float for money"
  rule for that one computation.

**Logging.** Only `app/insights.py` sets up a `logging.getLogger`; nothing configures handlers,
formatters, or log levels anywhere in the app. In production you'd want to configure logging
(e.g. via Uvicorn's `--log-config` or your process manager) rather than relying on defaults.

**No health check endpoint.** There's no `/healthz` or similar. If your deployment infra expects
one for readiness/liveness probes, you'll need to add it.

**Config surface.** Everything configurable today is in the table below (see README.md for the
same table with defaults).

| Variable | Read by | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | `app/insights.py` | Anthropic API auth for insights |
| `DATABASE_URL` | `app/db.py` | SQLAlchemy connection string |
| `FX_API_URL` | `app/routes.py` | FX rate lookup base URL |
| `API_BASE` | `ui/app.py` | API URL the Streamlit UI calls |

## Where to look next

- `README.md` — setup, running, full endpoint reference.
- `docs/ARCHITECTURE.md` — schema rationale, endpoint table, file layout, and the edge-case
  decisions referenced above.
- `tests/test_expenses.py` — the only executable spec of expected behavior; it monkeypatches the FX
  call and runs against an isolated SQLite file, so it's a decent reference for what's actually
  guaranteed vs. incidental.
