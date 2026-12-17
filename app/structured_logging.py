import json
import logging
import sys
from datetime import datetime, timezone


_ALLOWED_EVENTS = {"http_request", "db_health_failed"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.msg if isinstance(record.msg, str) and record.msg in _ALLOWED_EVENTS else "application_event",
        }
        for field in ("request_id", "method", "operation", "status_code", "result", "duration_ms", "component", "error_type"):
            value = getattr(record, field, None)
            if value is not None:
                entry[field] = value
        return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def configure_app_logging() -> logging.Logger:
    logger = logging.getLogger("auction_lab")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.disabled = False
    logging.getLogger("auction_lab.health").disabled = False
    logger.propagate = False
    return logger
