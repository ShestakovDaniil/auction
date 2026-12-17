from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "auction_http_requests_total",
    "HTTP requests handled by the auction application",
    ("method", "operation", "status"),
)

HTTP_ERRORS = Counter(
    "auction_http_errors_total",
    "HTTP responses with status 400 or higher",
    ("operation", "status"),
)

HTTP_DURATION = Histogram(
    "auction_http_request_duration_seconds",
    "Time spent handling an HTTP request",
    ("operation",),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)

APP_READY = Gauge(
    "auction_app_ready",
    "Result of the latest database-backed health check: 1=ready, 0=not ready",
)

BIDS_COMMITTED = Counter(
    "auction_bids_committed_total",
    "Bids successfully committed to the database",
)
