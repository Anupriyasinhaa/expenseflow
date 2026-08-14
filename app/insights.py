"""Generates natural-language spending insights from expense data via the Anthropic API."""
import logging
import os

import anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"
FALLBACK_MESSAGE = "Insights are temporarily unavailable. Please try again later."


def _summarize_expenses(expenses: list[dict]) -> str:
    """Builds a compact text summary of expenses for the prompt."""
    lines = [
        f"- {expense.get('amount_base_minor')} paise, category={expense.get('category')}, "
        f"status={expense.get('status')}"
        for expense in expenses
    ]
    return "\n".join(lines)


def generate_insight(expenses: list[dict]) -> str:
    """Asks Claude for three short bullet insights about a list of expenses.

    Each dict in `expenses` is expected to carry `amount_base_minor`, `category`,
    and `status` keys. Returns a fallback string on any API or network error.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        logger.error("ANTHROPIC_API_KEY is not set; cannot generate insight")
        return FALLBACK_MESSAGE

    summary = _summarize_expenses(expenses)
    prompt = (
        "Here is a summary of expenses (amount in minor units, category, status):\n"
        f"{summary}\n\n"
        "Give exactly three short bullet points of insights about this spending."
    )

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        return next(block.text for block in response.content if block.type == "text")
    except anthropic.APIConnectionError as e:
        logger.error("Network error while generating insight: %s", e)
        return FALLBACK_MESSAGE
    except anthropic.APIError as e:
        logger.error("Anthropic API error while generating insight: %s", e)
        return FALLBACK_MESSAGE
