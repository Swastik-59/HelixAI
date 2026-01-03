from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import asyncio
import signal
import os

from orchestrator.db.database import init_db
from orchestrator.messaging.redis_queue import redis_queue
from config.settings import settings
from orchestrator.api.routes import router
from orchestrator.api.worker_routes import router as worker_router
from orchestrator.api.websocket_routes import router as ws_router
from orchestrator.api.chat_routes import router as chat_router
from orchestrator.api.rag_routes import router as rag_router
from orchestrator.api.health_routes import router as health_router
from orchestrator.api.memory_routes import router as memory_router
from orchestrator.api.checkpoint_routes import router as checkpoint_router
from orchestrator.api.admin_routes import router as admin_router
from orchestrator.api.vision_routes import router as vision_router
from orchestrator.api.template_routes import router as template_router
from orchestrator.api.voice_routes import router as voice_router
from orchestrator.api.discussion_routes import router as discussion_router
from orchestrator.api.plugin_routes import router as plugin_router
from orchestrator.core.worker_monitor import worker_monitor
from orchestrator.monitoring.collector import MetricsCollector

# Scheduler imports
from orchestrator.core.scheduler.requeue import requeue_orphaned_tasks_loop
from orchestrator.core.scheduler.scheduler import scheduler_loop

# Middleware imports
from orchestrator.middleware import RateLimitMiddleware, rate_limiter, RequestValidationMiddleware

# Monitoring imports
from orchestrator.monitoring.metrics import MetricsMiddleware, metrics_endpoint
from orchestrator.monitoring.logging import (
    configure_logging,
    get_logger,
    TracingMiddleware,
)

# Configure structured logging at startup
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_JSON = os.getenv("LOG_JSON", "true").lower() == "true"
configure_logging(log_level=LOG_LEVEL, json_format=LOG_JSON)

logger = get_logger("helixai.orchestrator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events"""

    logger.info("orchestrator_starting", component="lifespan")

    # Initialize database
    logger.info("database_init", component="lifespan")
    await init_db()

    # Connect to Redis
    logger.info("redis_connecting", component="lifespan")
    await redis_queue.connect()

    # Load plugins
    logger.info("plugins_loading", component="lifespan")
    try:
        from orchestrator.plugins.loader import plugin_loader
        plugin_config = getattr(settings, 'plugin_config', {})
        results = await plugin_loader.load_all(plugin_config)
        loaded_count = sum(1 for s in results.values() if s == "loaded")
        logger.info("plugins_loaded", count=loaded_count, component="lifespan")
    except Exception as e:
        logger.warning("plugins_load_failed", error=str(e), component="lifespan")

    # Start worker health monitor
    logger.info("worker_monitor_starting", component="lifespan")
    worker_monitor_task = asyncio.create_task(worker_monitor.start())

    # Background scheduler tasks
    logger.info("scheduler_starting", component="lifespan")
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    # Start metrics collector (updates Prometheus gauges)
    metrics_collector = MetricsCollector()
    metrics_task = asyncio.create_task(metrics_collector.start(stop_event))

    scheduler_task = loop.create_task(scheduler_loop(stop_event))
    requeue_task = loop.create_task(requeue_orphaned_tasks_loop(stop_event))
    
    # Start rate limiter cleanup task
    rate_limiter.start_cleanup()

    logger.info("orchestrator_ready", component="lifespan")

    # Store stop event for graceful shutdown
    app.state.stop_event = stop_event
    app.state.background_tasks = [worker_monitor_task, metrics_task, scheduler_task, requeue_task]
    app.state.metrics_collector = metrics_collector

    try:
        yield
    finally:
        logger.info("orchestrator_shutting_down", component="lifespan")

        # Stop rate limiter cleanup
        rate_limiter.stop_cleanup()

        # Stop worker monitor
        await worker_monitor.stop()
        worker_monitor_task.cancel()

        # Stop metrics collector
        try:
            await metrics_collector.stop()
        except Exception:
            pass
        metrics_task.cancel()

        # Stop scheduler + requeue
        stop_event.set()
        scheduler_task.cancel()
        requeue_task.cancel()

        await asyncio.gather(worker_monitor_task, metrics_task, scheduler_task, requeue_task, return_exceptions=True)

        # Disconnect Redis
        await redis_queue.disconnect()

        logger.info("orchestrator_shutdown_complete", component="lifespan")


app = FastAPI(
    title="HelixAI Orchestrator",
    description="Multi-agent AI execution platform",
    version="0.1.0",
    lifespan=lifespan
)


# CORS middleware - must be added FIRST (runs last in request, first in response)
# This allows the desktop app (Electron) to communicate with the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for desktop app
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Add Prometheus metrics middleware
app.add_middleware(MetricsMiddleware)

# Add tracing middleware for distributed tracing
app.add_middleware(TracingMiddleware)

# Add rate limiting middleware
app.add_middleware(RateLimitMiddleware)

# Add request validation middleware
app.add_middleware(RequestValidationMiddleware)


# Include API routes
app.include_router(router, prefix="/api/v1", tags=["workflows"])
app.include_router(worker_router, prefix="/api/v1", tags=["workers"])
app.include_router(ws_router, prefix="/api/v1", tags=["websocket"])
app.include_router(chat_router, prefix="/api/v1", tags=["chat"])
app.include_router(rag_router, prefix="/api/v1", tags=["rag"])
app.include_router(vision_router, tags=["vision"])
app.include_router(voice_router, tags=["voice"])
app.include_router(template_router, tags=["templates"])
app.include_router(memory_router, prefix="/api/v1", tags=["memory"])
app.include_router(checkpoint_router, prefix="/api/v1", tags=["checkpoints"])
app.include_router(admin_router, prefix="/api/v1", tags=["admin"])
app.include_router(discussion_router, prefix="/api/v1", tags=["discussions"])
app.include_router(plugin_router, tags=["plugins"])
app.include_router(health_router, tags=["health"])


# Prometheus metrics endpoint
app.add_api_route("/metrics", metrics_endpoint, methods=["GET"], tags=["monitoring"])


@app.get("/")
async def root():
    return {
        "service": "HelixAI Orchestrator",
        "version": "0.1.0",
        "status": "running",
        "docs": "/docs",
        "health": "/health/detailed",
    }
