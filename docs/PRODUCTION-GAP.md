# Production Readiness Gap Audit

ExpenseFlow today is a PoC: a FastAPI app over a single SQLite file, no auth, no deployment
tooling. This audits it against a production bar across ten areas. Each section states the gap as
it exists in the code today, classifies it **Blocking** (must fix before handling real
financial/user data in a shared environment) or **Deferrable** (acceptable for a controlled pilot,
fix before general availability), and gives a rough effort estimate assuming one engineer familiar
with the codebase.

## Summary

| Area | Classification | Rough effort |
|---|---|---|
| Authentication and key rotation | Blocking | 3–5 days (API-key/JWT + roles) |
| Input validation | Partially blocking | 1–2 days |
| Rate limiting | Blocking | 2–4 days |
| Observability and logging | Blocking | 2–4 days (baseline) |
| Error handling | Blocking | 1–2 days |
| Database migrations and pooling | Blocking (at any real scale) | 3 days–2 weeks |
| Secrets management | Blocking (the `.gitignore` gap is urgent) | 1 hour–3 days |
| Tests and coverage | Blocking | 3–5 days |
| Deployment and health checks | Blocking | 2–3 days |
| Data privacy for expense data | Blocking | 2–4 days (plus policy decisions) |

## Authentication and key rotation

**Gap.** No authentication or authorization exists anywhere in the app. Every route in
`app/routes.py` — including `approve`/`reject`, which are the entire control point of the "approval"
half of the product — is reachable by anyone who can open a TCP connection to the port. There's no
notion of a logged-in user: `submitted_by` and `approved_by` are free-text strings the caller
supplies themselves (`app/schemas.py`), so a caller can approve their own expense and attribute it
to anyone. The one secret the app uses, `ANTHROPIC_API_KEY`, is a single static value read from
the environment at process start (`app/insights.py`) with no rotation mechanism — rotating it
requires editing `.env` and restarting the process, and there's no way to roll a new key in
without downtime or to detect a leaked key being misused.

**Classification.** Blocking. There is currently no way to know who submitted or approved any
expense, and no barrier to anyone doing either.

**Effort.** 3–5 days for a first pass: API-key or JWT-based auth on all routes, plus a minimal
role model (submitter vs. approver) so `approve`/`reject` require an approver role and can't be
self-serviced. More if this needs to integrate with an existing SSO/identity provider. Key
rotation for `ANTHROPIC_API_KEY` is cheap once secrets come from a real secrets manager (see
Secrets management) — rotation there is a config change, not new code.

## Input validation

**Gap.** Pydantic enforces type and length constraints (`ExpenseCreate` in `app/schemas.py`:
string lengths, `amount_minor > 0`, `currency` exactly 3 characters), but nothing validates
*domain* correctness:
- `currency` is any 3-character string — not checked against ISO 4217. A bogus code either 502s
  downstream (`get_exchange_rate` in `app/routes.py`) or, if it happens to collide with a real
  code the FX API recognizes, silently converts against the wrong currency.
- `amount_minor` has a floor (`> 0`) but no ceiling — nothing stops a submission of an
  absurd/overflowing value.
- `category` is unconstrained free text — no fixed set, so reporting/filtering by category is at
  the mercy of whatever string each caller happens to type (`"Travel"` vs `"travel"` vs
  `"Travle"` all land as different categories).
- No idempotency key on `POST /expenses/` — a client retry after a timeout creates a duplicate
  expense rather than being detected as the same request.

None of this is an injection risk (SQLAlchemy's ORM parameterizes all queries), but it's a data
quality and correctness gap.

**Classification.** Partially blocking. The currency allowlist matters most — a bad currency code
either breaks submission or silently misconverts money, which is the app's core function.
Category normalization and amount ceilings are deferrable but cheap enough to bundle in.

**Effort.** 1–2 days: a `currency` allowlist/enum, an upper bound on `amount_minor`, and an
`Idempotency-Key` header handled on submit.

## Rate limiting

**Gap.** There is no rate limiting anywhere — no middleware, no per-IP/per-user throttling. Two
endpoints call paid or rate-limited external services synchronously per request: `POST
/expenses/` calls the FX API, and `GET /expenses/reports/insights` calls the Anthropic API. Since
insights has no caching, every call re-summarizes and re-calls Claude even if no expenses changed
since the last call. An unauthenticated, unthrottled endpoint that triggers a metered third-party
API call per request is a direct cost/DoS exposure.

**Classification.** Blocking, primarily because of the unbounded-cost exposure on the insights
endpoint once it's reachable from anywhere.

**Effort.** 2–4 days: request-rate limiting middleware (e.g. `slowapi` or a small Starlette
middleware backed by Redis for multi-instance deployments), plus a short-TTL cache in front of
`generate_insight` (~1 additional day) so repeated calls don't each hit the Anthropic API.

## Observability and logging

**Gap.** Exactly one `logging.getLogger` call exists in the whole app (`app/insights.py`), used
only for the two caught-error branches there. There is no request logging, no structured logging,
no correlation/request IDs, no metrics (request counts, latencies, error rates), and no tracing.
Nothing configures log level, format, or destination — whatever Uvicorn prints by default is the
entire operational visibility into this service. In production there would be no way to answer
"who called what, when, and how long did it take" or to alert on error-rate spikes.

**Classification.** Blocking — this is the difference between being able to operate the service
and not.

**Effort.** 2–4 days for a credible baseline: structured request logging middleware (method, path,
status, latency, a generated request ID), consistent use of `logging` instead of print/silent
failure throughout `app/routes.py`, and basic metrics export. A full tracing/dashboards setup is
additional, scoped separately once there's a metrics backend to point at.

## Error handling

**Gap.** Error handling is inconsistent and incomplete:
- `get_exchange_rate` (`app/routes.py`) only catches a missing target-currency rate (`KeyError` →
  clean `502`). Timeouts, DNS failures, and non-2xx responses from the FX API raise uncaught
  `httpx` exceptions that surface as bare, unhandled `500`s — documented as a known gap in
  `docs/ARCHITECTURE.md` Edge Case 2, and still unfixed in code.
- The approve/reject flow (`_transition` in `app/routes.py`) uses check-then-act (read status,
  check pending, then update) rather than an atomic conditional update. Two simultaneous
  decisions on the same expense can both pass the pending check before either commits, so the
  second write silently overwrites the first instead of getting `409` — documented as Edge Case 1
  in `docs/ARCHITECTURE.md`, also unfixed.
- There's no global exception handler, so any unhandled exception anywhere returns FastAPI's
  default error shape rather than the app's own error envelope — callers get an inconsistent
  response shape depending on which code path failed.

**Classification.** Blocking. The race condition undermines the "approval" guarantee that is half
of the product's stated purpose, and unhandled 500s on a common failure mode (FX API hiccup) make
the core submit flow flaky in a way callers can't distinguish from a bug.

**Effort.** 1–2 days: wrap the FX call in `try/except httpx.HTTPError` → `502` (small, already
scoped in the architecture doc); change `_transition` to a single conditional `UPDATE ... WHERE
status='pending'` checked by row count instead of read-then-write; add a global exception handler
for a consistent error envelope.

## Database migrations and pooling

**Gap.** There is no migration tool (no Alembic or equivalent). Schema evolution is a hand-rolled
`_add_missing_columns` function in `app/db.py` that only knows how to add columns that don't exist
yet — it can't rename, drop, change a column's type, or backfill data, and there's no version
table recording which migrations have run. Rolling back a bad schema change means restoring from a
backup, not running a `down` migration. Separately, the app is built on a single SQLite file
(`app/db.py`, `DATABASE_URL` default `sqlite:///./expenseflow.db`) with `check_same_thread=False`
and no pool configuration — SQLite has no real concurrent-writer story, so this doesn't extend to
multiple Uvicorn worker processes or a horizontally scaled deployment without switching database
engines entirely.

**Classification.** Blocking for anything beyond a single-instance pilot. The lack of real
migrations is a risk the moment the schema needs to change again in a shared environment; the
SQLite single-writer model caps this at one process indefinitely.

**Effort.** Adding Alembic on top of the current SQLite setup: ~2–3 days. Migrating to a real
server database (Postgres) with proper pool sizing (`QueuePool`, sized to expected concurrency)
and rewriting the SQLite-specific `connect_args`: roughly 1–2 weeks including data migration and
re-validating the FX-conversion and status-transition logic against the new engine.

## Secrets management

**Gap.** Secrets are read from environment variables via `python-dotenv` (`load_dotenv()` in
`app/db.py`, `load_dotenv(override=True)` in `app/insights.py`) — reasonable for local dev, but
there is no secrets-manager integration for a real deployment (no Vault, no cloud secrets manager),
and no rotation path beyond editing `.env` and restarting the process. More urgently: **this repo
has no `.gitignore` at all**, and `.env` — which currently holds a live `ANTHROPIC_API_KEY` — shows
up as an untracked file in `git status`. There is nothing today preventing `git add -A` /
`git add .` from committing that key (and the SQLite `.db` files) directly into version control.

**Classification.** Blocking. The missing `.gitignore` is an active, immediate risk independent of
any production deployment — it should be fixed regardless of what else in this list gets
prioritized.

**Effort.** Adding a `.gitignore` covering `.env`, `*.db`, `.venv/`, `__pycache__/`: under an hour,
plus confirming the key currently in `.env` gets rotated since it may already be exposed locally.
Full secrets-manager integration (Vault/AWS Secrets Manager/etc.) with rotation support: 2–3 days.

## Tests and coverage

**Gap.** `tests/test_expenses.py` has 5 tests, all against the core submit/approve/reject flow,
with the FX call monkeypatched. Not covered at all: the insights endpoint (`app/insights.py` has
zero tests — neither the success path nor either fallback branch), `GET /expenses/` filtering by
`category` (only implicitly exercised, no dedicated test), any pydantic validation failure path
(no test asserts a `422` for a bad `currency` length, non-positive `amount_minor`, etc.), the FX
`502` path or the unhandled-exception path on FX failure, and the approve/reject race condition
itself has no regression test (unsurprising, since it isn't fixed yet). There's no coverage
tooling installed (`pytest-cov` isn't in `requirements.txt`), so there's no visibility into how
much of the code the existing tests actually exercise.

**Classification.** Blocking. Insights and validation-failure paths are completely dark; shipping
changes to either with no test signal is how regressions reach production undetected.

**Effort.** 3–5 days: add `pytest-cov` and set a coverage baseline/gate; tests for insights
(mocking the Anthropic client, covering missing-key and API-error fallback branches); validation
failure tests (422s); FX-failure tests (502 and, once fixed, the previously-unhandled path); a
regression test for the approve/reject race once that's fixed.

## Deployment and health checks

**Gap.** There is no Dockerfile, no CI pipeline, no process manager configuration (systemd unit,
supervisor config, etc.) checked into the repo — deployment today is "someone runs `uvicorn`
manually." There's no health check endpoint (`/healthz` or similar), so no load balancer or
orchestrator has anything to poll for readiness/liveness. The Streamlit UI and the API are two
independent processes with no startup ordering or dependency management between them, and the
API's own default port (8000 via bare `uvicorn`) doesn't match the UI's default expectation
(`API_BASE` default `http://127.0.0.1:8021` in `ui/app.py`) unless one is explicitly overridden —
see `README.md`.

**Classification.** Blocking. Without a health check there's no way for infrastructure to know the
service is up versus merely listening (e.g. mid-startup before `init_db()` completes, or wedged),
and without any deployment artifact this can't be deployed repeatably today.

**Effort.** 2–3 days: a `/healthz` route (verifying DB connectivity, not just "process is alive"),
a Dockerfile, and a minimal CI workflow that runs `pytest` on push. Wiring that into whatever
orchestrator/host is chosen is additional and environment-specific.

## Data privacy for expense data

**Gap.** Expense rows include `submitted_by` and `approved_by` as free-text identifiers
(`app/models.py`) — depending on what a real deployment puts in those fields (names, emails,
employee IDs), this is personal data with no stated retention policy, no deletion/export path, and
no field-level access control (anyone who can read `GET /expenses/{id}` or list expenses sees
everyone's submissions, amounts, and approver identities — see Authentication above). Data
crosses two third-party boundaries with no data-handling agreement referenced in the repo: the raw
converted amount and category go to the FX API's request params (`get_exchange_rate` sends
`currency` codes only, not amounts, so exposure there is limited to which currencies are in use),
and full expense records (`amount_base_minor`, `category`, `status` for every row) are sent to the
Anthropic API on every `insights` call (`_summarize_expenses` in `app/insights.py`) with no
minimization, redaction, or per-user scoping — one caller's insights request sends *everyone's*
expense data to a third-party API. There is no data-at-rest encryption (plain SQLite file) and no
documented retention or deletion policy for `expenseflow.db`.

**Classification.** Blocking, specifically the insights endpoint sending all users' financial data
to a third party on every call with no scoping or minimization, and the lack of any access control
on who can read whose expense data.

**Effort.** 2–4 days of engineering (scope insights to the requesting user/team rather than the
whole table; strip `submitted_by`/`approved_by` from the summary sent to Anthropic since they
aren't needed for spending insights; add at-rest encryption or move to a database engine that
supports it) — but the harder part is a policy decision this audit can't make: what expense data
is allowed to leave the system at all, and what retention period applies. That should be settled
before scoping the engineering work precisely.
