import logging
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import get_db
from app.storage import check_storage_connection

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/")
def root():
    return {
        "name": "AI Animation Studio API",
        "version": "0.4.0",
        "status": "running",
    }

@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))

        return {
            "status": "ok",
            "database": "connected",
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        )

@router.get("/health/storage")
def storage_health():
    try:
        return check_storage_connection()

    except (BotoCoreError, ClientError, KeyError):
        raise HTTPException(
            status_code=503,
            detail="RustFS connection failed",
        )
