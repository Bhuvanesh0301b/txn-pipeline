import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import engine, Base
from app.models import Job, Transaction, JobSummary  # register models
from app.api.routes import router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="AI-Powered Transaction Processing Pipeline",
    description="Backend + DevOps Intern Assignment",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    """Auto-create tables on startup (idempotent)."""
    logger.info("Creating database tables if not exist…")
    Base.metadata.create_all(bind=engine)
    logger.info("Database ready.")


app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok"}
