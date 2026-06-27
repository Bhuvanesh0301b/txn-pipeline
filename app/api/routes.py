import os
import uuid
import shutil
import logging
from typing import Optional

from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.job import Job, Transaction, JobSummary, JobStatus
from app.api.schemas import (
    JobCreateResponse, JobStatusResponse, JobResultsResponse,
    JobListItem, JobStatusSummary, TransactionOut
)
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/jobs", tags=["jobs"])


# ──────────────────────────────────────────────────────────────────────────────
# POST /jobs/upload
# ──────────────────────────────────────────────────────────────────────────────
@router.post("/upload", response_model=JobCreateResponse, status_code=202)
async def upload_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Accept CSV upload, create a job, enqueue processing."""
    if not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files are accepted.")

    # Save file
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    job_id = str(uuid.uuid4())
    dest = os.path.join(settings.UPLOAD_DIR, f"{job_id}_{file.filename}")
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # Create DB record
    job = Job(id=job_id, filename=file.filename, status=JobStatus.pending)
    db.add(job)
    db.commit()

    # Enqueue (import here to avoid circular imports at module level)
    from app.workers.tasks import process_job
    process_job.delay(job_id, dest)

    return JobCreateResponse(job_id=job_id, status="pending", message="Job enqueued successfully.")


# ──────────────────────────────────────────────────────────────────────────────
# GET /jobs/{job_id}/status
# ──────────────────────────────────────────────────────────────────────────────
@router.get("/{job_id}/status", response_model=JobStatusResponse)
def get_job_status(job_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    summary_out = None
    if job.status == JobStatus.completed and job.summary:
        s = job.summary
        summary_out = JobStatusSummary(
            total_spend_inr=s.total_spend_inr,
            total_spend_usd=s.total_spend_usd,
            anomaly_count=s.anomaly_count,
            risk_level=s.risk_level,
            narrative=s.narrative,
        )

    return JobStatusResponse(
        job_id=job.id,
        status=job.status.value,
        filename=job.filename,
        row_count_raw=job.row_count_raw or 0,
        row_count_clean=job.row_count_clean or 0,
        created_at=job.created_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        summary=summary_out,
    )


# ──────────────────────────────────────────────────────────────────────────────
# GET /jobs/{job_id}/results
# ──────────────────────────────────────────────────────────────────────────────
@router.get("/{job_id}/results", response_model=JobResultsResponse)
def get_job_results(job_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != JobStatus.completed:
        raise HTTPException(
            status_code=202,
            detail=f"Job is not yet completed. Current status: {job.status.value}",
        )

    transactions = db.query(Transaction).filter(Transaction.job_id == job_id).all()

    def txn_to_out(t: Transaction) -> TransactionOut:
        return TransactionOut(
            txn_id=t.txn_id,
            date=t.date,
            merchant=t.merchant,
            amount=t.amount,
            currency=t.currency,
            status=t.status,
            category=t.category,
            account_id=t.account_id,
            notes=t.notes,
            is_anomaly=t.is_anomaly,
            anomaly_reason=t.anomaly_reason,
            llm_category=t.llm_category,
            llm_failed=t.llm_failed,
        )

    all_txns = [txn_to_out(t) for t in transactions]
    anomalies = [t for t in all_txns if t.is_anomaly]

    s = job.summary
    return JobResultsResponse(
        job_id=job_id,
        status=job.status.value,
        transactions=all_txns,
        anomalies=anomalies,
        category_breakdown=s.category_breakdown if s else None,
        top_merchants=s.top_merchants if s else None,
        narrative=s.narrative if s else None,
        risk_level=s.risk_level if s else None,
        total_spend_inr=s.total_spend_inr if s else None,
        total_spend_usd=s.total_spend_usd if s else None,
    )


# ──────────────────────────────────────────────────────────────────────────────
# GET /jobs
# ──────────────────────────────────────────────────────────────────────────────
@router.get("", response_model=list[JobListItem])
def list_jobs(
    status: Optional[str] = Query(None, description="Filter by status"),
    db: Session = Depends(get_db),
):
    query = db.query(Job)
    if status:
        try:
            status_enum = JobStatus(status.lower())
            query = query.filter(Job.status == status_enum)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid status '{status}'. Use: pending, processing, completed, failed")

    jobs = query.order_by(Job.created_at.desc()).all()
    return [
        JobListItem(
            job_id=j.id,
            status=j.status.value,
            filename=j.filename,
            row_count_raw=j.row_count_raw or 0,
            row_count_clean=j.row_count_clean or 0,
            created_at=j.created_at,
            completed_at=j.completed_at,
        )
        for j in jobs
    ]
