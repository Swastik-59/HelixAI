"""
HelixAI Monitoring Module

Provides:
- Prometheus metrics (metrics.py)
- Structured logging with trace context (logging.py)
"""

from orchestrator.monitoring.metrics import (
    MetricsMiddleware,
    metrics_endpoint,
    track_task_completion,
    track_queue_push,
    track_queue_pull,
    update_queue_depth,
    update_worker_count,
    track_llm_tokens,
    track_llm_generation,
    track_rag_ingest,
    track_rag_search,
)

from orchestrator.monitoring.logging import (
    configure_logging,
    get_logger,
    get_api_logger,
    get_worker_logger,
    get_scheduler_logger,
    get_db_logger,
    TracingMiddleware,
    TaskLoggingContext,
    WorkerLoggingContext,
    log_function_call,
)

__all__ = [
    # Metrics
    "MetricsMiddleware",
    "metrics_endpoint",
    "track_task_completion",
    "track_queue_push",
    "track_queue_pull",
    "update_queue_depth",
    "update_worker_count",
    "track_llm_tokens",
    "track_llm_generation",
    "track_rag_ingest",
    "track_rag_search",
    # Logging
    "configure_logging",
    "get_logger",
    "get_api_logger",
    "get_worker_logger",
    "get_scheduler_logger",
    "get_db_logger",
    "TracingMiddleware",
    "TaskLoggingContext",
    "WorkerLoggingContext",
    "log_function_call",
]