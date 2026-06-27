"""
LLM service using Gemini 2.0 Flash.
  - classify_categories: batch classify uncategorised transactions.
  - generate_narrative: produce a JSON summary.
  - Retries up to 3 times with exponential backoff.
"""
import json
import time
import httpx
import logging
from typing import List, Dict, Any

from app.config import settings

logger = logging.getLogger(__name__)

VALID_CATEGORIES = [
    "Food", "Shopping", "Travel", "Transport",
    "Utilities", "Cash Withdrawal", "Entertainment", "Other"
]

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.0-flash:generateContent"
)


def _call_gemini(prompt: str, retries: int = 3) -> str:
    """Call Gemini API with exponential backoff. Raises on all retries failed."""
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise ValueError("GEMINI_API_KEY not configured")

    last_exc = None
    for attempt in range(retries):
        try:
            resp = httpx.post(
                GEMINI_URL,
                params={"key": api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048},
                },
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as exc:
            last_exc = exc
            wait = 2 ** attempt
            logger.warning(f"Gemini call attempt {attempt + 1} failed: {exc}. Retrying in {wait}s...")
            time.sleep(wait)

    raise last_exc


def classify_categories(transactions: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Given a list of transaction dicts, return {txn_id: category} for each.
    """
    if not transactions:
        return {}

    rows_text = "\n".join(
        f"{i+1}. txn_id={t['txn_id']} merchant={t['merchant']} "
        f"amount={t['amount']} {t['currency']} notes={t.get('notes','')}"
        for i, t in enumerate(transactions)
    )

    prompt = f"""You are a financial transaction classifier.
For each transaction below, assign exactly ONE category from this list:
Food, Shopping, Travel, Transport, Utilities, Cash Withdrawal, Entertainment, Other

Rules:
- Swiggy/Zomato → Food
- Flipkart/Amazon → Shopping
- MakeMyTrip/IRCTC → Travel
- Ola → Transport
- Jio Recharge → Utilities
- HDFC ATM → Cash Withdrawal
- BookMyShow → Entertainment

Transactions:
{rows_text}

Return ONLY valid JSON, no markdown, no explanation:
{{"results": [{{"txn_id": "...", "category": "..."}}]}}
"""

    try:
        raw = _call_gemini(prompt)
        raw = raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        data = json.loads(raw)
        return {item["txn_id"]: item["category"] for item in data.get("results", [])}
    except Exception as exc:
        logger.error(f"classify_categories failed: {exc}")
        return {}


def generate_narrative(
    total_inr: float,
    total_usd: float,
    category_breakdown: Dict[str, float],
    top_merchants: List[Dict],
    anomaly_count: int,
    row_count: int,
) -> Dict[str, Any]:
    """
    Returns a dict: {narrative, risk_level}.
    Falls back to a rule-based narrative if Gemini is unavailable.
    """
    prompt = f"""You are a financial analyst. Produce a JSON summary of the following data.

Stats:
- Total transactions (after cleaning): {row_count}
- Total spend INR: {total_inr:.2f}
- Total spend USD: {total_usd:.2f}
- Anomaly count: {anomaly_count}
- Category breakdown (INR): {json.dumps(category_breakdown)}
- Top merchants: {json.dumps(top_merchants)}

Return ONLY valid JSON with these exact keys (no markdown, no extra text):
{{
  "narrative": "<2-3 sentence spending summary>",
  "risk_level": "<low|medium|high>"
}}

risk_level logic: high if anomaly_count > 5 or any single merchant total > 100000;
medium if anomaly_count > 2; else low.
"""
    try:
        raw = _call_gemini(prompt)
        raw = raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        result = json.loads(raw)
        logger.info("Gemini narrative generated successfully.")
        return result
    except Exception as exc:
        logger.error(f"generate_narrative Gemini call failed: {exc}. Using rule-based fallback.")
        return _rule_based_narrative(
            total_inr, total_usd, category_breakdown, top_merchants, anomaly_count
        )


def _rule_based_narrative(
    total_inr: float,
    total_usd: float,
    category_breakdown: Dict[str, float],
    top_merchants: List[Dict],
    anomaly_count: int,
) -> Dict[str, Any]:
    """Fallback narrative generated from rules when Gemini is unavailable."""

    # Risk level
    top_merchant_total = max((m["total"] for m in top_merchants), default=0)
    if anomaly_count > 5 or top_merchant_total > 100000:
        risk_level = "high"
    elif anomaly_count > 2:
        risk_level = "medium"
    else:
        risk_level = "low"

    # Top category
    top_cat = max(category_breakdown, key=category_breakdown.get) if category_breakdown else "Unknown"
    top_merchant_name = top_merchants[0]["merchant"] if top_merchants else "Unknown"
    top_merchant_amt = top_merchants[0]["total"] if top_merchants else 0

    narrative = (
        f"Total spending amounts to ₹{total_inr:,.2f} INR and ${total_usd:,.2f} USD across "
        f"{sum(1 for _ in category_breakdown)} categories. "
        f"The highest spend category is {top_cat}, with {top_merchant_name} being the top merchant "
        f"at ₹{top_merchant_amt:,.2f}. "
        f"{anomaly_count} anomalous transactions were detected, indicating a {risk_level} risk profile."
    )

    return {"narrative": narrative, "risk_level": risk_level}