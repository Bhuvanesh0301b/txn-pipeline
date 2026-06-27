# AI-Powered Transaction Processing Pipeline

**Backend + DevOps Intern Assignment**

---

## Architecture Overview

```
Client
  │
  ▼
FastAPI (port 8000)
  │
  ├── POST /jobs/upload      → saves CSV, creates Job(pending), enqueues Celery task
  ├── GET  /jobs/{id}/status → polls current job status
  ├── GET  /jobs/{id}/results→ full structured output once completed
  └── GET  /jobs             → list all jobs (with ?status= filter)

Celery Worker (same image, different CMD)
  │  consumes from Redis
  └── process_job task
        ├── a) Clean CSV (dates, amounts, casing, dedup)
        ├── b) Detect anomalies (statistical + currency mismatch)
        ├── c) LLM classify uncategorised rows (Gemini 1.5 Flash, batched)
        ├── d) LLM narrative summary (1 call → JSON)
        └── e) Persist to PostgreSQL

PostgreSQL (port 5432)
  ├── jobs
  ├── transactions
  └── job_summaries

Redis (port 6379) — broker + result backend
```

---

## Stack

| Component | Technology |
|-----------|-----------|
| API | FastAPI + Uvicorn |
| Database | PostgreSQL 15 |
| Job Queue | Celery + Redis |
| LLM | Gemini 1.5 Flash (free tier) |
| Containerisation | Docker + Docker Compose |

---

## Prerequisites

- Docker Desktop (or Docker Engine + Compose plugin)
- A **free Gemini API key** → https://aistudio.google.com/app/apikey

---

## Setup & Run (from scratch)

### 1. Clone / extract the project

```bash
git clone <your-repo-url>
cd txn-pipeline
```

### 2. Set your Gemini API key

```bash
cp .env.example .env
# Edit .env and replace `your_gemini_api_key_here` with your actual key
```

### 3. Start all services

```bash
docker compose up --build
```

This starts **4 containers**: PostgreSQL, Redis, API, Worker.  
The API auto-creates all database tables on startup.  
Wait for the log line: `Database ready.`

### 4. Verify health

```bash
curl http://localhost:8000/health
# → {"status":"ok"}
```

---

## API Usage — curl Examples

### Upload a CSV for processing

```bash
curl -X POST http://localhost:8000/jobs/upload \
  -F "file=@transactions.csv"
```

**Response:**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "pending",
  "message": "Job enqueued successfully."
}
```

---

### Poll job status

```bash
curl http://localhost:8000/jobs/<job_id>/status
```

**Response (while processing):**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "processing",
  "filename": "transactions.csv",
  "row_count_raw": 95,
  "row_count_clean": 78,
  "created_at": "2024-07-15T10:00:00",
  "completed_at": null,
  "summary": null
}
```

**Response (completed):**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "completed",
  "row_count_raw": 95,
  "row_count_clean": 78,
  "summary": {
    "total_spend_inr": 542831.45,
    "total_spend_usd": 63822.75,
    "anomaly_count": 12,
    "risk_level": "high",
    "narrative": "Spending is dominated by Travel and Utilities..."
  }
}
```

---

### Get full results

```bash
curl http://localhost:8000/jobs/<job_id>/results
```

**Response:**
```json
{
  "job_id": "a1b2c3d4-...",
  "status": "completed",
  "transactions": [
    {
      "txn_id": "TXN1065",
      "date": "2024-09-04",
      "merchant": "Flipkart",
      "amount": 10882.55,
      "currency": "INR",
      "status": "SUCCESS",
      "category": "Shopping",
      "account_id": "ACC003",
      "notes": "Refund expected",
      "is_anomaly": false,
      "anomaly_reason": "",
      "llm_category": null,
      "llm_failed": false
    }
  ],
  "anomalies": [
    {
      "txn_id": "TXN2003",
      "merchant": "IRCTC",
      "amount": 193647.29,
      "is_anomaly": true,
      "anomaly_reason": "Amount 193647.29 exceeds 3× account median (9419.89)"
    }
  ],
  "category_breakdown": {
    "Shopping": 95821.10,
    "Travel": 74392.50,
    "Utilities": 68420.30
  },
  "top_merchants": [
    {"merchant": "Jio Recharge", "total": 175917.65},
    {"merchant": "IRCTC", "total": 193647.29},
    {"merchant": "Flipkart", "total": 146100.68}
  ],
  "narrative": "The account shows high-value outlier transactions from IRCTC and Flipkart, suggesting potential fraud or data entry errors. Domestic merchants like Swiggy and Ola appear with USD currency which is anomalous.",
  "risk_level": "high",
  "total_spend_inr": 542831.45,
  "total_spend_usd": 63822.75
}
```

---

### List all jobs

```bash
curl http://localhost:8000/jobs

# Filter by status
curl "http://localhost:8000/jobs?status=completed"
curl "http://localhost:8000/jobs?status=pending"
```

---

## Interactive API Docs

Once running, visit: **http://localhost:8000/docs**

Swagger UI lets you upload files and test all endpoints interactively.

---

## Project Structure

```
txn-pipeline/
├── docker-compose.yml          # Orchestrates all 4 services
├── Dockerfile                  # Single image used by api + worker
├── requirements.txt
├── .env.example                # Copy to .env, add Gemini key
├── transactions.csv            # Sample data (provided)
└── app/
    ├── main.py                 # FastAPI app + startup hook
    ├── config.py               # Settings from env vars
    ├── database.py             # SQLAlchemy engine + session
    ├── models/
    │   └── job.py              # Job, Transaction, JobSummary ORM models
    ├── api/
    │   ├── routes.py           # All 4 endpoints
    │   └── schemas.py          # Pydantic request/response models
    ├── services/
    │   ├── cleaner.py          # Data cleaning pipeline
    │   ├── anomaly.py          # Statistical + currency anomaly detection
    │   └── llm.py              # Gemini API wrapper (batch + retry)
    └── workers/
        ├── celery_app.py       # Celery config
        └── tasks.py            # process_job task (full pipeline)
```

---

## Data Cleaning Details

| Issue | Fix |
|-------|-----|
| Mixed dates (`DD-MM-YYYY`, `YYYY/MM/DD`) | Normalised to ISO 8601 `YYYY-MM-DD` |
| `$` prefix on amounts | Stripped, cast to float |
| Inconsistent `currency` casing (`inr` → `INR`) | `.upper()` |
| Inconsistent `status` casing (`success` → `SUCCESS`) | `.upper()` |
| Missing `category` | Filled with `"Uncategorised"` |
| Blank `txn_id` | Auto-generated `AUTO-XXXXXXXX` |
| Exact duplicate rows | `drop_duplicates()` |

## Anomaly Detection Rules

1. **Statistical outlier**: `amount > 3 × account_median` per `account_id`
2. **Currency mismatch**: USD used at domestic-only brands (Swiggy, Ola, IRCTC, Zomato, Jio Recharge, HDFC ATM, BookMyShow)

## LLM Integration

- **Classification**: uncategorised transactions batched into a single Gemini call
- **Narrative**: one Gemini call produces `{narrative, risk_level}` JSON
- **Retry**: 3 attempts with exponential backoff (2s, 4s, 8s)
- **Failure handling**: marks `llm_failed=true` per batch, job continues

---

## Stopping the project

```bash
docker compose down          # stop containers
docker compose down -v       # stop + delete volumes (fresh start)
```
