from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from datetime import datetime


class JobCreateResponse(BaseModel):
    job_id: str
    status: str
    message: str


class JobStatusSummary(BaseModel):
    total_spend_inr: Optional[float] = None
    total_spend_usd: Optional[float] = None
    anomaly_count: Optional[int] = None
    risk_level: Optional[str] = None
    narrative: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    filename: str
    row_count_raw: int
    row_count_clean: int
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    summary: Optional[JobStatusSummary] = None


class TransactionOut(BaseModel):
    txn_id: Optional[str]
    date: Optional[str]
    merchant: Optional[str]
    amount: Optional[float]
    currency: Optional[str]
    status: Optional[str]
    category: Optional[str]
    account_id: Optional[str]
    notes: Optional[str]
    is_anomaly: bool
    anomaly_reason: Optional[str]
    llm_category: Optional[str]
    llm_failed: bool


class JobResultsResponse(BaseModel):
    job_id: str
    status: str
    transactions: List[TransactionOut]
    anomalies: List[TransactionOut]
    category_breakdown: Optional[Dict[str, float]] = None
    top_merchants: Optional[List[Dict[str, Any]]] = None
    narrative: Optional[str] = None
    risk_level: Optional[str] = None
    total_spend_inr: Optional[float] = None
    total_spend_usd: Optional[float] = None


class JobListItem(BaseModel):
    job_id: str
    status: str
    filename: str
    row_count_raw: int
    row_count_clean: int
    created_at: datetime
    completed_at: Optional[datetime] = None
