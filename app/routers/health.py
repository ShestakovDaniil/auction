import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db
from app.metrics import APP_READY

router = APIRouter()
logger = logging.getLogger("auction_lab.health")


@router.get("/health", tags=["system"])
def health(request: Request, db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        APP_READY.set(0)
        logger.error(
            "db_health_failed",
            extra={
                "request_id": getattr(request.state, "request_id", None),
                "component": "database",
                "error_type": type(exc).__name__,
            },
        )
        raise HTTPException(status_code=503, detail="База данных недоступна") from exc
    APP_READY.set(1)
    return {"status": "ok"}


@router.get("/version", tags=["system"])
def version():
    return {"version": os.environ.get("APP_VERSION", "dev")}
