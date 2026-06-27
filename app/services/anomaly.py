"""
Anomaly detection:
  Rule 1 – Statistical outlier: amount > 3× the account's median amount.
  Rule 2 – Currency mismatch: USD transaction at a domestic-only brand.
"""
import pandas as pd

DOMESTIC_ONLY = {"swiggy", "ola", "irctc", "zomato", "jio recharge", "hdfc atm", "bookmyshow"}


def detect(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["is_anomaly"] = False
    df["anomaly_reason"] = ""

    # ── Rule 1: statistical outlier per account ──────────────────────────
    medians = (
        df.dropna(subset=["amount"])
        .groupby("account_id")["amount"]
        .median()
    )
    for idx, row in df.iterrows():
        account = row["account_id"]
        amt = row["amount"]
        if pd.isna(amt) or account not in medians.index:
            continue
        median = medians[account]
        if median > 0 and amt > 3 * median:
            df.at[idx, "is_anomaly"] = True
            reasons = df.at[idx, "anomaly_reason"]
            reason = f"Amount {amt:.2f} exceeds 3× account median ({median:.2f})"
            df.at[idx, "anomaly_reason"] = (reasons + "; " + reason).lstrip("; ")

    # ── Rule 2: currency mismatch ────────────────────────────────────────
    for idx, row in df.iterrows():
        if str(row.get("currency", "")).upper() == "USD":
            merchant = str(row.get("merchant", "")).lower().strip()
            if merchant in DOMESTIC_ONLY:
                df.at[idx, "is_anomaly"] = True
                reasons = df.at[idx, "anomaly_reason"]
                reason = f"USD currency used at domestic-only merchant '{row['merchant']}'"
                df.at[idx, "anomaly_reason"] = (reasons + "; " + reason).lstrip("; ")

    return df
