"""
Prometheus Metrics for HelixAI Orchestrator

Metrics exposed:
- helixai_tasks_total: Counter of tasks by status, worker_type
- helixai_task_duration_seconds: Histogram of task execution time
- helixai_queue_depth: Gauge of pending tasks per capability
- helixai_workers_active: Gauge of active workers by type
- helixai_api_request_duration_seconds: Histogram of API latency
- helixai_workflows_total: Counter of workflows by status
"""
from prometheus_client import Counter, Histogram, Gauge, Info, generate_latest, CONTENT_TYPE_LATEST
from functools import wraps
import time
from typing import Callable
from starlette.requests import Request
from starlette.responses import Response


# ============================================================
# TASK METRICS
# ============================================================

# Counter: Total tasks processed
TASKS_TOTAL = Counter(
    'helixai_tasks_total',
    'Total number of tasks processed',
    ['status', 'worker_type', 'capability']
)

# Histogram: Task execution duration
TASK_DURATION = Histogram(
    'helixai_task_duration_seconds',
    'Task execution duration in seconds',
    ['worker_type', 'capability'],
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0]
)

# Gauge: Tasks currently in each state
TASKS_IN_STATE = Gauge(
    'helixai_tasks_in_state',
    'Number of tasks in each state',
    ['status']
)


# ============================================================
# QUEUE METRICS
# ============================================================

# Gauge: Queue depth per capability stream
QUEUE_DEPTH = Gauge(
    'helixai_queue_depth',
    'Number of pending messages in queue',
    ['capability']
)

# Counter: Messages pushed to queue
QUEUE_MESSAGES_PUSHED = Counter(
    'helixai_queue_messages_pushed_total',
    'Total messages pushed to queue',
    ['capability']
)

# Counter: Messages pulled from queue
QUEUE_MESSAGES_PULLED = Counter(
    'helixai_queue_messages_pulled_total',
    'Total messages pulled from queue',
    ['capability', 'worker_id']
)


# ============================================================
# WORKER METRICS
# ============================================================

# Gauge: Active workers by type
WORKERS_ACTIVE = Gauge(
    'helixai_workers_active',
    'Number of active workers',
    ['worker_type']
)

# Gauge: Worker status (1=healthy, 0=unhealthy)
WORKER_HEALTH = Gauge(
    'helixai_worker_health',
    'Worker health status',
    ['worker_id', 'worker_type']
)

# Counter: Tasks completed per worker
WORKER_TASKS_COMPLETED = Counter(
    'helixai_worker_tasks_completed_total',
    'Tasks completed by worker',
    ['worker_id', 'worker_type']
)

# Counter: Tasks failed per worker
WORKER_TASKS_FAILED = Counter(
    'helixai_worker_tasks_failed_total',
    'Tasks failed by worker',
    ['worker_id', 'worker_type']
)


# ============================================================
# WORKFLOW METRICS
# ============================================================

# Counter: Total workflows
WORKFLOWS_TOTAL = Counter(
    'helixai_workflows_total',
    'Total workflows created',
    ['status']
)

# Histogram: Workflow completion time
WORKFLOW_DURATION = Histogram(
    'helixai_workflow_duration_seconds',
    'Workflow completion duration in seconds',
    buckets=[1.0, 5.0, 10.0, 30.0, 60.0, 300.0, 600.0, 1800.0]
)

# Gauge: Active workflows
WORKFLOWS_ACTIVE = Gauge(
    'helixai_workflows_active',
    'Number of currently running workflows'
)


# ============================================================
# API METRICS
# ============================================================

# Histogram: API request duration
API_REQUEST_DURATION = Histogram(
    'helixai_api_request_duration_seconds',
    'API request duration in seconds',
    ['method', 'endpoint', 'status_code'],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
)

# Counter: API requests total
API_REQUESTS_TOTAL = Counter(
    'helixai_api_requests_total',
    'Total API requests',
    ['method', 'endpoint', 'status_code']
)

# Counter: API errors
API_ERRORS_TOTAL = Counter(
    'helixai_api_errors_total',
    'Total API errors',
    ['method', 'endpoint', 'error_type']
)


# ============================================================
# LLM METRICS
# ============================================================

# Counter: Tokens processed
LLM_TOKENS_TOTAL = Counter(
    'helixai_llm_tokens_total',
    'Total LLM tokens processed',
    ['model', 'type']  # type: prompt, completion
)

# Histogram: LLM generation time
LLM_GENERATION_DURATION = Histogram(
    'helixai_llm_generation_duration_seconds',
    'LLM generation duration in seconds',
    ['model'],
    buckets=[0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0]
)


# ============================================================
# RAG METRICS
# ============================================================

# Counter: Documents ingested
RAG_DOCUMENTS_INGESTED = Counter(
    'helixai_rag_documents_ingested_total',
    'Total documents ingested',
    ['collection']
)

# Counter: Searches performed
RAG_SEARCHES_TOTAL = Counter(
    'helixai_rag_searches_total',
    'Total RAG searches performed',
    ['collection']
)

# Histogram: Search latency
RAG_SEARCH_DURATION = Histogram(
    'helixai_rag_search_duration_seconds',
    'RAG search duration in seconds',
    ['collection'],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5]
)


# ============================================================
# SYSTEM METRICS  
# ============================================================

# Info: Build information
BUILD_INFO = Info(
    'helixai_build',
    'HelixAI build information'
)

# Set build info once at startup
BUILD_INFO.info({
    'version': '0.1.0',
    'component': 'orchestrator'
})


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def track_task_completion(worker_type: str, capability: str, status: str, duration: float):
    """Record task completion metrics"""
    TASKS_TOTAL.labels(status=status, worker_type=worker_type, capability=capability).inc()
    if status == 'completed':
        TASK_DURATION.labels(worker_type=worker_type, capability=capability).observe(duration)


def track_queue_push(capability: str):
    """Record message pushed to queue"""
    QUEUE_MESSAGES_PUSHED.labels(capability=capability).inc()


def track_queue_pull(capability: str, worker_id: str):
    """Record message pulled from queue"""
    QUEUE_MESSAGES_PULLED.labels(capability=capability, worker_id=worker_id).inc()


def update_queue_depth(capability: str, depth: int):
    """Update queue depth gauge"""
    QUEUE_DEPTH.labels(capability=capability).set(depth)


def update_worker_count(worker_type: str, count: int):
    """Update active worker count"""
    WORKERS_ACTIVE.labels(worker_type=worker_type).set(count)


def track_llm_tokens(model: str, prompt_tokens: int, completion_tokens: int):
    """Track LLM token usage"""
    LLM_TOKENS_TOTAL.labels(model=model, type='prompt').inc(prompt_tokens)
    LLM_TOKENS_TOTAL.labels(model=model, type='completion').inc(completion_tokens)


def track_llm_generation(model: str, duration: float):
    """Track LLM generation time"""
    LLM_GENERATION_DURATION.labels(model=model).observe(duration)


def track_rag_ingest(collection: str, doc_count: int):
    """Track RAG document ingestion"""
    RAG_DOCUMENTS_INGESTED.labels(collection=collection).inc(doc_count)


def track_rag_search(collection: str, duration: float):
    """Track RAG search"""
    RAG_SEARCHES_TOTAL.labels(collection=collection).inc()
    RAG_SEARCH_DURATION.labels(collection=collection).observe(duration)


# ============================================================
# MIDDLEWARE
# ============================================================

class MetricsMiddleware:
    """ASGI middleware to track API request metrics"""
    
    def __init__(self, app):
        self.app = app
    
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        
        # Skip metrics endpoint to avoid recursion
        path = scope.get("path", "")
        if path == "/metrics":
            return await self.app(scope, receive, send)
        
        start_time = time.time()
        status_code = 500  # Default in case of error
        
        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)
        
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.time() - start_time
            method = scope.get("method", "UNKNOWN")
            
            # Normalize endpoint path (remove UUIDs)
            endpoint = self._normalize_path(path)
            
            API_REQUEST_DURATION.labels(
                method=method,
                endpoint=endpoint,
                status_code=str(status_code)
            ).observe(duration)
            
            API_REQUESTS_TOTAL.labels(
                method=method,
                endpoint=endpoint,
                status_code=str(status_code)
            ).inc()
    
    def _normalize_path(self, path: str) -> str:
        """Normalize path by replacing UUIDs with placeholder"""
        import re
        # Replace UUIDs with {id}
        uuid_pattern = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
        return re.sub(uuid_pattern, '{id}', path)


# ============================================================
# METRICS ENDPOINT
# ============================================================

async def metrics_endpoint(request: Request) -> Response:
    """Prometheus metrics endpoint handler"""
    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST
    )
