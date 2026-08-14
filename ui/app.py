"""Streamlit front end for the ExpenseFlow API: submit expenses, list them, and generate insights."""
import os

import httpx
import pandas as pd
import streamlit as st

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8021")

STATUS_LABELS = {
    "pending": "Pending",
    "approved": "Approved",
    "rejected": "Rejected",
}

STATUS_COLORS = {
    "Pending": "background-color: #fff3cd; color: #664d03;",
    "Approved": "background-color: #d1e7dd; color: #0f5132;",
    "Rejected": "background-color: #f8d7da; color: #842029;",
}

# Maps a Streamlit widget `key` to the background color of its button, so each
# action/filter button can get its own color via a CSS class Streamlit derives
# from the key (`st-key-<key>`).
BUTTON_COLORS = {
    "filter_all_btn": "#6c757d",
    "filter_pending_btn": "#ffc107",
    "filter_approved_btn": "#198754",
    "filter_rejected_btn": "#dc3545",
    "approve_btn": "#198754",
    "reject_btn": "#dc3545",
    "refresh_submit_btn": "#0d6efd",
    "refresh_decide_btn": "#0d6efd",
    "refresh_table_btn": "#0d6efd",
    "refresh_insights_btn": "#0d6efd",
}


def _inject_button_styles() -> None:
    """Color-code specific buttons by their widget key via injected CSS."""
    rules = "\n".join(
        f'.st-key-{key} button {{background-color: {color} !important; '
        f"color: white !important; border: none !important; font-weight: 600;}}\n"
        f".st-key-{key} button:hover {{filter: brightness(1.12); color: white !important;}}"
        for key, color in BUTTON_COLORS.items()
    )
    st.markdown(f"<style>{rules}</style>", unsafe_allow_html=True)


def _request(method: str, path: str, **kwargs: object) -> httpx.Response | None:
    """Call the API and return the response, or show a friendly error and return None."""
    try:
        response = httpx.request(method, f"{API_BASE}{path}", timeout=10.0, **kwargs)
        response.raise_for_status()
        return response
    except httpx.ConnectError:
        st.error(f"Could not connect to the API at {API_BASE}. Is it running?")
    except httpx.TimeoutException:
        st.error(f"The request to {API_BASE} timed out. Please try again.")
    except httpx.HTTPStatusError as exc:
        st.error(f"API returned an error ({exc.response.status_code}): {exc.response.text}")
    return None


def _format_amount(amount_minor: int, currency: str) -> str:
    """Format an integer minor-units amount as a two-decimal currency string."""
    symbol = "₹" if currency.upper() == "INR" else f"{currency.upper()} "
    return f"{symbol}{amount_minor / 100:.2f}"


def _format_expenses_for_display(expenses: list[dict]) -> pd.DataFrame:
    """Build a display-only table with formatted currency amounts and clear status labels."""
    return pd.DataFrame(
        [
            {
                "ID": expense["id"],
                "Description": expense["description"],
                "Amount": _format_amount(expense["amount_minor"], expense["currency"]),
                "Amount (base)": _format_amount(expense["amount_base_minor"], expense["base_currency"]),
                "Category": expense["category"],
                "Submitted by": expense["submitted_by"],
                "Status": STATUS_LABELS.get(expense["status"], expense["status"]),
                "Approved by": expense.get("approved_by") or "",
                "Rejection reason": expense.get("rejection_reason") or "",
                "Created at": expense["created_at"],
            }
            for expense in expenses
        ]
    )


def _style_status(value: str) -> str:
    """Return a CSS style string that color-codes a status label."""
    return STATUS_COLORS.get(value, "")


if "expense_in_flight" not in st.session_state:
    st.session_state.expense_in_flight = False
if "pending_payload" not in st.session_state:
    st.session_state.pending_payload = None
if "status_filter" not in st.session_state:
    st.session_state.status_filter = None

st.title("ExpenseFlow")
st.caption("Submit expenses, review submissions, and generate spending insights.")
_inject_button_styles()

st.header("Submit an expense")
if st.button("🔄 Refresh", key="refresh_submit_btn"):
    st.rerun()
with st.form("submit_expense"):
    description = st.text_input("Description")
    amount_minor = st.number_input("Amount (minor units, e.g. paise/cents)", min_value=1, step=1)
    currency = st.text_input("Currency", value="INR", max_chars=3)
    category = st.text_input("Category")
    submitted_by = st.text_input("Submitted by")
    submit_clicked = st.form_submit_button(
        "Submit expense", disabled=st.session_state.expense_in_flight
    )

if submit_clicked and not st.session_state.expense_in_flight:
    st.session_state.expense_in_flight = True
    st.session_state.pending_payload = {
        "description": description,
        "amount_minor": int(amount_minor),
        "currency": currency,
        "category": category,
        "submitted_by": submitted_by,
    }
    st.rerun()

if st.session_state.expense_in_flight:
    with st.spinner("Submitting expense..."):
        response = _request("POST", "/expenses/", json=st.session_state.pending_payload)
    st.session_state.expense_in_flight = False
    st.session_state.pending_payload = None
    if response is not None:
        st.success("Expense submitted.")
        st.json(response.json())

st.header("Approve or reject an expense")
if st.button("🔄 Refresh", key="refresh_decide_btn"):
    st.rerun()
with st.form("approve_reject_expense"):
    action_expense_id = st.number_input("Expense ID", min_value=1, step=1)
    approved_by = st.text_input("Approved by (required to approve)")
    rejection_reason = st.text_input("Rejection reason (required to reject)")
    approve_col, reject_col = st.columns(2)
    with approve_col:
        approve_clicked = st.form_submit_button("✅ Approve", key="approve_btn")
    with reject_col:
        reject_clicked = st.form_submit_button("❌ Reject", key="reject_btn")

if approve_clicked:
    if not approved_by.strip():
        st.error("Enter who is approving this expense.")
    else:
        response = _request(
            "POST", f"/expenses/{int(action_expense_id)}/approve", json={"approved_by": approved_by}
        )
        if response is not None:
            st.success(f"Expense {int(action_expense_id)} approved by {approved_by}.")
            st.json(response.json())

if reject_clicked:
    if not rejection_reason.strip():
        st.error("Enter a reason for rejecting this expense.")
    else:
        response = _request(
            "POST",
            f"/expenses/{int(action_expense_id)}/reject",
            json={"rejection_reason": rejection_reason},
        )
        if response is not None:
            st.success(f"Expense {int(action_expense_id)} rejected.")
            st.json(response.json())

st.header("Expenses")
if st.button("🔄 Refresh", key="refresh_table_btn"):
    st.rerun()

filter_all, filter_pending, filter_approved, filter_rejected = st.columns(4)
with filter_all:
    if st.button("All", key="filter_all_btn"):
        st.session_state.status_filter = None
with filter_pending:
    if st.button("🕒 Pending", key="filter_pending_btn"):
        st.session_state.status_filter = "pending"
with filter_approved:
    if st.button("✅ Approved", key="filter_approved_btn"):
        st.session_state.status_filter = "approved"
with filter_rejected:
    if st.button("❌ Rejected", key="filter_rejected_btn"):
        st.session_state.status_filter = "rejected"

params = {"status": st.session_state.status_filter} if st.session_state.status_filter else {}
expenses_response = _request("GET", "/expenses/", params=params)
if expenses_response is not None:
    expenses = expenses_response.json()
    if expenses:
        table = _format_expenses_for_display(expenses)
        st.dataframe(table.style.map(_style_status, subset=["Status"]))
    else:
        st.info("No expenses yet.")

st.header("Insights")
if st.button("🔄 Refresh", key="refresh_insights_btn"):
    st.rerun()
if st.button("Generate insights"):
    insights_response = _request("GET", "/expenses/reports/insights")
    if insights_response is not None:
        st.markdown(insights_response.json()["insight"])
