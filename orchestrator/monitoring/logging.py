"""
Structured Logging Configuration for HelixAI

Provides JSON-formatted logs with trace IDs for distributed tracing,
correlation IDs for request tracking, and context enrichment.
"""

import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime
from functools import wraps
from typing import Any, Callable, Dict, Optional

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

# Context variables for distributed tracing
trace_id_var: ContextVar[Optional[str]] = ContextVar("trace_id", default=None)
span_id_var: ContextVar[Optional[str]] = ContextVar("span_id", default=None)
request_id_var: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
workflow_id_var: ContextVar[Optional[str]] = ContextVar("workflow_id", default=None)
task_id_var: ContextVar[Optional[str]] = ContextVar("task_id", default=None)
worker_id_var: ContextVar[Optional[str]] = ContextVar("worker_id", default=None)


def generate_trace_id() -> str:
    """Generate a unique trace ID."""
    return str(uuid.uuid4())


def generate_span_id() -> str:
    """Generate a unique span ID (shorter format)."""
    return uuid.uuid4().hex[:16]


def add_trace_context(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: Dict[str, Any],
) -> Dict[str, Any]:
    """Processor that adds trace context to all log entries."""
    trace_id = trace_id_var.get()
    span_id = span_id_var.get()
    request_id = request_id_var.get()
    workflow_id = workflow_id_var.get()
    task_id = task_id_var.get()
    worker_id = worker_id_var.get()

    if trace_id:
        event_dict["trace_id"] = trace_id
    if span_id:
        event_dict["span_id"] = span_id
    if request_id:
        event_dict["request_id"] = request_id
    if workflow_id:
        event_dict["workflow_id"] = workflow_id
    if task_id:
        event_dict["task_id"] = task_id
    if worker_id:
        event_dict["worker_id"] = worker_id

    return event_dict


def add_timestamp(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: Dict[str, Any],
) -> Dict[str, Any]:
    """Add ISO timestamp to log entries."""
    event_dict["timestamp"] = datetime.utcnow().isoformat() + "Z"
    return event_dict


def add_service_info(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: Dict[str, Any],
) -> Dict[str, Any]:
    """Add service metadata to log entries."""
    event_dict["service"] = "helixai"
    event_dict["version"] = "0.1.0"
    return event_dict


# Sensitive data patterns to mask in logs
SENSITIVE_PATTERNS = [
    "api_key", "apikey", "api-key",
    "secret", "password", "passwd",
    "token", "bearer", "authorization",
    "credential", "private_key", "privatekey",
]


def mask_sensitive_data(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: Dict[str, Any],
) -> Dict[str, Any]:
    """Mask sensitive data in log entries to prevent credential leakage."""
    def mask_value(value: Any) -> Any:
        if isinstance(value, str) and len(value) > 8:
            return value[:4] + "****" + value[-4:]
        elif isinstance(value, str):
            return "****"
        return value
    
    def check_and_mask(key: str, value: Any) -> Any:
        key_lower = key.lower()
        for pattern in SENSITIVE_PATTERNS:
            if pattern in key_lower:
                return mask_value(value)
        if isinstance(value, dict):
            return {k: check_and_mask(k, v) for k, v in value.items()}
        return value
    
    for key in list(event_dict.keys()):
        event_dict[key] = check_and_mask(key, event_dict[key])
    
    return event_dict


def configure_logging(
    log_level: str = "INFO",
    json_format: bool = True,
    include_timestamps: bool = True,
) -> None:
    """
    Configure structured logging for the application.

    Args:
        log_level: Minimum log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        json_format: If True, output logs as JSON; otherwise use colored console format
        include_timestamps: Whether to add timestamps to each log entry
    """
    # Shared processors for all log entries
    shared_processors = [
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
        add_trace_context,
        add_service_info,
        mask_sensitive_data,  # Mask sensitive data before logging
    ]

    if include_timestamps:
        shared_processors.insert(0, add_timestamp)

    # Renderer based on format preference
    if json_format:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    # Configure structlog
    structlog.configure(
        processors=shared_processors
        + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Configure stdlib logging
    formatter = structlog.stdlib.ProcessorFormatter(
        processor=renderer,
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers = []
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, log_level.upper()))

    # Reduce noise from third-party libraries
    for noisy_logger in ["httpx", "httpcore", "urllib3", "asyncio"]:
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)


def get_logger(name: str = "helixai") -> structlog.stdlib.BoundLogger:
    """
    Get a structured logger instance.

    Args:
        name: Logger name (usually __name__ of the module)

    Returns:
        Configured structlog logger
    """
    return structlog.get_logger(name)


class TracingMiddleware(BaseHTTPMiddleware):
    """
    Starlette middleware that adds trace context to all requests.
    
    Extracts trace/span IDs from headers if present, or generates new ones.
    Sets context variables for use in downstream logging.
    """

    async def dispatch(self, request: Request, call_next):
        # Extract or generate trace context
        trace_id = request.headers.get("X-Trace-ID") or generate_trace_id()
        span_id = generate_span_id()
        request_id = request.headers.get("X-Request-ID") or generate_trace_id()

        # Set context variables
        trace_id_var.set(trace_id)
        span_id_var.set(span_id)
        request_id_var.set(request_id)

        logger = get_logger("helixai.api")

        # Log request start
        logger.info(
            "request_started",
            method=request.method,
            path=request.url.path,
            client_ip=request.client.host if request.client else None,
        )

        try:
            response = await call_next(request)

            # Log request completion
            logger.info(
                "request_completed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
            )

            # Add trace headers to response
            response.headers["X-Trace-ID"] = trace_id
            response.headers["X-Span-ID"] = span_id
            response.headers["X-Request-ID"] = request_id

            return response

        except Exception as e:
            logger.error(
                "request_failed",
                method=request.method,
                path=request.url.path,
                error=str(e),
                error_type=type(e).__name__,
            )
            raise

        finally:
            # Clear context variables
            trace_id_var.set(None)
            span_id_var.set(None)
            request_id_var.set(None)


class TaskLoggingContext:
    """
    Context manager for task-scoped logging.
    
    Automatically sets task_id and workflow_id in log context.
    """

    def __init__(self, task_id: str, workflow_id: Optional[str] = None):
        self.task_id = task_id
        self.workflow_id = workflow_id
        self.old_task_id = None
        self.old_workflow_id = None

    def __enter__(self):
        self.old_task_id = task_id_var.get()
        self.old_workflow_id = workflow_id_var.get()
        task_id_var.set(self.task_id)
        if self.workflow_id:
            workflow_id_var.set(self.workflow_id)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        task_id_var.set(self.old_task_id)
        workflow_id_var.set(self.old_workflow_id)
        return False


class WorkerLoggingContext:
    """
    Context manager for worker-scoped logging.
    
    Automatically sets worker_id in log context.
    """

    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self.old_worker_id = None

    def __enter__(self):
        self.old_worker_id = worker_id_var.get()
        worker_id_var.set(self.worker_id)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        worker_id_var.set(self.old_worker_id)
        return False


def log_function_call(logger: structlog.stdlib.BoundLogger = None):
    """
    Decorator that logs function entry and exit with timing.
    
    Args:
        logger: Logger instance to use (defaults to module logger)
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            _logger = logger or get_logger(func.__module__)
            start_time = datetime.utcnow()

            _logger.debug(
                "function_enter",
                function=func.__name__,
                args_count=len(args),
                kwargs_keys=list(kwargs.keys()),
            )

            try:
                result = await func(*args, **kwargs)
                duration_ms = (datetime.utcnow() - start_time).total_seconds() * 1000

                _logger.debug(
                    "function_exit",
                    function=func.__name__,
                    duration_ms=round(duration_ms, 2),
                    success=True,
                )
                return result

            except Exception as e:
                duration_ms = (datetime.utcnow() - start_time).total_seconds() * 1000

                _logger.error(
                    "function_error",
                    function=func.__name__,
                    duration_ms=round(duration_ms, 2),
                    error=str(e),
                    error_type=type(e).__name__,
                )
                raise

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            _logger = logger or get_logger(func.__module__)
            start_time = datetime.utcnow()

            _logger.debug(
                "function_enter",
                function=func.__name__,
                args_count=len(args),
                kwargs_keys=list(kwargs.keys()),
            )

            try:
                result = func(*args, **kwargs)
                duration_ms = (datetime.utcnow() - start_time).total_seconds() * 1000

                _logger.debug(
                    "function_exit",
                    function=func.__name__,
                    duration_ms=round(duration_ms, 2),
                    success=True,
                )
                return result

            except Exception as e:
                duration_ms = (datetime.utcnow() - start_time).total_seconds() * 1000

                _logger.error(
                    "function_error",
                    function=func.__name__,
                    duration_ms=round(duration_ms, 2),
                    error=str(e),
                    error_type=type(e).__name__,
                )
                raise

        import asyncio
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper

    return decorator


# Pre-configured loggers for common components
def get_api_logger() -> structlog.stdlib.BoundLogger:
    """Get logger for API layer."""
    return get_logger("helixai.api")


def get_worker_logger() -> structlog.stdlib.BoundLogger:
    """Get logger for worker components."""
    return get_logger("helixai.worker")


def get_scheduler_logger() -> structlog.stdlib.BoundLogger:
    """Get logger for scheduler."""
    return get_logger("helixai.scheduler")


def get_db_logger() -> structlog.stdlib.BoundLogger:
    """Get logger for database operations."""
    return get_logger("helixai.db")
