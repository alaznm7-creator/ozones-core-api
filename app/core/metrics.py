"""Prometheus metrics helper with graceful fallback if optional lib is absent."""

try:
    from prometheus_client import Counter, Histogram, generate_latest

    REQUEST_COUNT = Counter(
        "ozones_http_requests_total",
        "Total HTTP requests",
        ["method", "path", "status"],
    )
    REQUEST_LATENCY = Histogram(
        "ozones_http_request_duration_seconds",
        "HTTP request latency in seconds",
        ["method", "path"],
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    REQUEST_COUNT = None  # type: ignore[assignment]
    REQUEST_LATENCY = None  # type: ignore[assignment]
    PROMETHEUS_AVAILABLE = False

    def generate_latest() -> bytes:  # type: ignore[misc]
        return b"# prometheus_client not installed\n"
