"""
Data cleaning pipeline:
  1. Normalise date → ISO 8601
  2. Strip $ from amounts
  3. Uppercase currency + status
  4. Fill missing category with 'Uncategorised'
  5. Remove exact duplicate rows
  6. Assign auto-generated txn_id where blank
"""
import re
import uuid
import pandas as pd
from typing import Tuple, Optional


_DATE_FORMATS = [
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%Y-%m-%d",
]


def _parse_date(raw: str) -> str:
    """Try each known format; return ISO 8601 or keep original on failure."""
    if pd.isna(raw) or str(raw).strip() == "":
        return ""
    raw = str(raw).strip()
    for fmt in _DATE_FORMATS:
        try:
            return pd.to_datetime(raw, format=fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # fallback – pandas generic parser (handles 2024-02-29 leap-year edge case)
    try:
        return pd.to_datetime(raw).strftime("%Y-%m-%d")
    except Exception:
        return raw  # return as-is rather than losing the row


def _strip_currency_symbol(val) -> Optional[float]:
    if pd.isna(val):
        return None
    cleaned = re.sub(r"[^\d.]", "", str(val))
    try:
        return float(cleaned)
    except ValueError:
        return None


def clean(df: pd.DataFrame) -> Tuple[pd.DataFrame, int]:
    """
    Returns (cleaned_df, raw_row_count).
    cleaned_df has the same columns as the input.
    """
    raw_count = len(df)

    # ── 1. Normalise dates ──────────────────────────────────────────────────
    df["date"] = df["date"].apply(_parse_date)

    # ── 2. Strip currency symbols from amount ───────────────────────────────
    df["amount"] = df["amount"].apply(_strip_currency_symbol)

    # ── 3. Uppercase currency + status ─────────────────────────────────────
    df["currency"] = df["currency"].str.upper().str.strip()
    df["status"] = df["status"].str.upper().str.strip()

    # ── 4. Fill missing category ────────────────────────────────────────────
    df["category"] = df["category"].fillna("").str.strip()
    df.loc[df["category"] == "", "category"] = "Uncategorised"

    # ── 5. Fill missing txn_id ──────────────────────────────────────────────
    mask = df["txn_id"].isna() | (df["txn_id"].astype(str).str.strip() == "")
    df.loc[mask, "txn_id"] = [f"AUTO-{uuid.uuid4().hex[:8].upper()}" for _ in range(mask.sum())]

    # ── 6. Remove exact duplicate rows ─────────────────────────────────────
    df = df.drop_duplicates()

    return df.reset_index(drop=True), raw_count
