"""
Celery task: process_job
Pipeline: clean → anomaly → LLM classify → LLM narrative → persist
"""
import os
import logging
import pandas as pd
from datetime import datetime

from app.workers.celery_app import celery_app
from app.database import SessionLocal
from app.models.job import Job, Transaction, JobSummary, JobStatus
from app.services.cleaner import clean
from app.services.anomaly import detect
from app.services import llm

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name="process_job")
def process_job(self, job_id: str, filepath: str):
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            logger.error(f"Job {job_id} not found")
            return

        # ── Mark processing ────────────────────────────────────────────────
        job.status = JobStatus.processing
        db.commit()

        # ── Load CSV ──────────────────────────────────────────────────────
        df = pd.read_csv(filepath, dtype=str, keep_default_na=False)
        # Replace empty strings with NaN for numeric parsing
        df = df.replace("", None)

        # ── a) Clean ──────────────────────────────────────────────────────
        df, raw_count = clean(df)
        job.row_count_raw = raw_count
        job.row_count_clean = len(df)
        db.commit()

        # ── b) Anomaly Detection ──────────────────────────────────────────
        df = detect(df)

        # ── c) LLM Category Classification (batch) ────────────────────────
        uncategorised_mask = df["category"].str.lower() == "uncategorised"
        uncategorised_rows = df[uncategorised_mask]

        if not uncategorised_rows.empty:
            batch = uncategorised_rows[["txn_id", "merchant", "amount", "currency", "notes"]].to_dict("records")
            # Convert amount to float-safe string
            for r in batch:
                try:
                    r["amount"] = float(r["amount"]) if r["amount"] else 0.0
                except Exception:
                    r["amount"] = 0.0

            try:
                category_map = llm.classify_categories(batch)
                if category_map:
                    for idx in uncategorised_rows.index:
                        txn_id = df.at[idx, "txn_id"]
                        if txn_id in category_map:
                            df.at[idx, "llm_category"] = category_map[txn_id]
                            df.at[idx, "category"] = category_map[txn_id]
                else:
                    df.loc[uncategorised_mask, "llm_failed"] = True
            except Exception as exc:
                logger.error(f"LLM classification failed: {exc}")
                df.loc[uncategorised_mask, "llm_failed"] = True

        # Ensure llm columns exist
        if "llm_category" not in df.columns:
            df["llm_category"] = None
        if "llm_failed" not in df.columns:
            df["llm_failed"] = False

        # ── Persist transactions ──────────────────────────────────────────
        db.query(Transaction).filter(Transaction.job_id == job_id).delete()
        txn_objects = []
        for _, row in df.iterrows():
            try:
                amount_val = float(row["amount"]) if row["amount"] is not None else None
            except Exception:
                amount_val = None

            txn_objects.append(Transaction(
                job_id=job_id,
                txn_id=str(row.get("txn_id", "") or ""),
                date=str(row.get("date", "") or ""),
                merchant=str(row.get("merchant", "") or ""),
                amount=amount_val,
                currency=str(row.get("currency", "") or ""),
                status=str(row.get("status", "") or ""),
                category=str(row.get("category", "") or ""),
                account_id=str(row.get("account_id", "") or ""),
                notes=str(row.get("notes", "") or ""),
                is_anomaly=bool(row.get("is_anomaly", False)),
                anomaly_reason=str(row.get("anomaly_reason", "") or ""),
                llm_category=str(row.get("llm_category", "") or "") or None,
                llm_failed=bool(row.get("llm_failed", False)),
            ))
        db.bulk_save_objects(txn_objects)
        db.commit()

        # ── d) LLM Narrative Summary ─────────────────────────────────────
        # Convert to plain Python float to avoid np.float64 PostgreSQL error
        total_inr = float(df[df["currency"] == "INR"]["amount"].dropna().sum())
        total_usd = float(df[df["currency"] == "USD"]["amount"].dropna().sum())
        anomaly_count = int(df["is_anomaly"].sum())

        # Category breakdown (INR) — force plain Python floats
        cat_breakdown = {
            k: round(float(v), 2)
            for k, v in (
                df[df["currency"] == "INR"]
                .groupby("category")["amount"]
                .sum()
                .dropna()
                .to_dict()
                .items()
            )
        }

        # Top 3 merchants by total amount — force plain Python floats
        top_merchants_df = (
            df.groupby("merchant")["amount"]
            .sum()
            .dropna()
            .sort_values(ascending=False)
            .head(3)
            .reset_index()
        )
        top_merchants = [
            {"merchant": str(r["merchant"]), "total": round(float(r["amount"]), 2)}
            for _, r in top_merchants_df.iterrows()
        ]

        narrative_data = llm.generate_narrative(
            total_inr=total_inr,
            total_usd=total_usd,
            category_breakdown=cat_breakdown,
            top_merchants=top_merchants,
            anomaly_count=anomaly_count,
            row_count=len(df),
        )

        # ── Persist summary ───────────────────────────────────────────────
        existing_summary = db.query(JobSummary).filter(JobSummary.job_id == job_id).first()
        if existing_summary:
            db.delete(existing_summary)
            db.commit()

        summary = JobSummary(
            job_id=job_id,
            total_spend_inr=round(total_inr, 2),
            total_spend_usd=round(total_usd, 2),
            top_merchants=top_merchants,
            anomaly_count=anomaly_count,
            narrative=narrative_data.get("narrative", ""),
            risk_level=narrative_data.get("risk_level", "medium"),
            category_breakdown=cat_breakdown,
        )
        db.add(summary)

        job.status = JobStatus.completed
        job.completed_at = datetime.utcnow()
        db.commit()
        logger.info(f"Job {job_id} completed successfully.")

    except Exception as exc:
        logger.exception(f"Job {job_id} failed: {exc}")
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            if job:
                job.status = JobStatus.failed
                job.error_message = str(exc)
                db.commit()
        except Exception:
            pass
    finally:
        db.close()