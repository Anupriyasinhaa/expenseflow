# 1. Store money as integer minor units

## Status

Accepted. In effect for `amount_minor` and `amount_base_minor` on the `expenses` table
(`app/models.py`), and enforced at the input boundary by `ExpenseCreate.amount_minor: int`
(`app/schemas.py`).

## Context

Every expense has an amount in its original currency and a converted amount in the base currency
(INR). Both values are persisted, compared (`> 0` validation), summed for reporting, and shown to
users. We needed one representation that is exact under arithmetic and storage, and unambiguous
across currencies with different minor-unit conventions (e.g. USD cents vs. JPY, which has no
minor unit).

## Decision

Store every money amount as an **integer count of minor units** (paise for INR, cents for USD,
etc.) — never as a float, and never as a decimal-string type. `amount_minor` is the amount as
submitted in the original `currency`; `amount_base_minor` is that amount converted to INR minor
units at submission time. Both are plain SQLite `INTEGER` columns via SQLAlchemy `Integer`.
Display-only formatting (e.g. the Streamlit UI's `_format_amount`) divides by 100 solely for
presentation and never feeds that value back into storage or arithmetic.

## Alternatives considered

- **Float (e.g. `REAL`/Python `float`).** Rejected: binary floating-point can't represent most
  decimal fractions exactly, so repeated arithmetic (sums, FX conversion) silently drifts by
  fractions of a minor unit, which compounds over many rows. Unacceptable for financial data.
- **`Decimal` / SQL `NUMERIC`.** Decimal-exact and would have avoided the float precision issue
  we still carry in FX conversion (see Consequences), but it's a heavier type to move through
  JSON: pydantic/FastAPI serialize `Decimal` as a JSON string or a float depending on config,
  SQLite has no native `NUMERIC` storage (SQLAlchemy emulates it), and every client (Streamlit UI,
  future consumers) would need decimal-aware parsing instead of treating the field as a plain
  number. For a PoC, integers avoid that whole class of serialization decisions.
- **String-encoded amounts.** Exact, but pushes all arithmetic into application code with manual
  parsing at every read, and loses the ability to use SQL-side numeric comparisons/sums for free.

## Consequences

**Positive:**
- Arithmetic is exact and reproducible: summing, comparing, and validating (`amount_minor > 0`)
  behave exactly like integer math because they are integer math.
- Simple, boring JSON representation — `amount_minor` is just a number, no client-side decimal
  library required.
- Matches SQLite's native `INTEGER` type with no emulation layer.

**Negative / follow-ups:**
- Every currency's minor-unit scale must be applied at the edges: division by 100 for
  display (`ui/app.py::_format_amount`) assumes a two-decimal minor unit, which is wrong for
  zero-decimal currencies (e.g. JPY) or three-decimal ones (e.g. KWD). Not currently handled —
  `currency` is stored but the minor-unit scale per currency is not looked up anywhere.
  Introducing a non-INR/USD-shaped currency into the demo would produce a wrong displayed amount
  even though the stored integer is correct.
- The "no float" discipline is violated for `amount_base_minor`'s FX conversion: `fx_rate` arrives
  from the FX API as a JSON float, and `amount_base_minor` is computed as
  `round(amount_minor * rate)` in Python float arithmetic (`app/routes.py::submit_expense`). This
  can be off by ±1 minor unit versus a decimal-exact calculation. This is a known, documented gap
  (`docs/ARCHITECTURE.md`, Edge Case 3) with a proposed fix (convert `rate` via `Decimal(str(rate))`
  before multiplying) that has not been applied yet — tracked here as the reason integers alone
  don't fully close out the "never float for money" rule.
- `fx_rate` itself is stored as `REAL`, deliberately outside this rule, since it's kept for
  display/audit only and the persisted `amount_base_minor` — not `fx_rate` — is the value that
  must be exact.
