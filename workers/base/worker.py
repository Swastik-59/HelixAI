# workers/base/worker.py
import asyncio
import uuid
import httpx
import os
from typing import Optional, Dict, Any, List, Set
from datetime import datetime
from aiohttp import web
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import update
from config.settings import settings
from orchestrator.db.models import Task, TaskStatus
from orchestrator.messaging.redis_queue import RedisQueue

# Retry configuration
DEFAULT_MAX_RETRIES = int(os.getenv("WORKER_MAX_RETRIES", "3"))
DEFAULT_RETRY_DELAY = float(os.getenv("WORKER_RETRY_DELAY", "1.0"))  # seconds
RETRY_BACKOFF_MULTIPLIER = float(os.getenv("WORKER_RETRY_BACKOFF", "2.0"))
RETRY_MAX_DELAY = float(os.getenv("WORKER_RETRY_MAX_DELAY", "30.0"))  # Maximum delay ceiling

# Import structured logging
try:
    from orchestrator.monitoring.logging import (
        configure_logging,
        get_worker_logger,
        WorkerLoggingContext,
        TaskLoggingContext,
    )
    # Configure logging for workers
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    LOG_JSON = os.getenv("LOG_JSON", "false").lower() == "true"
    configure_logging(log_level=LOG_LEVEL, json_format=LOG_JSON)
    logger = get_worker_logger()
    STRUCTURED_LOGGING = True
except ImportError:
    # Fallback if monitoring module not available
    STRUCTURED_LOGGING = False
    logger = None


class BaseWorker:
    def __init__(self, worker_type: str = "dummy", capabilities: Optional[List[str]] = None, health_port: Optional[int] = None):
        """
        worker_type: human readable type
        capabilities: list of capability strings this worker supports (e.g. ["llm"])
        health_port: optional port for HTTP health endpoint (auto-assigned if None)
        """
        self.worker_id = str(uuid.uuid4())
        self.worker_type = worker_type
        self.capabilities = capabilities or [worker_type]
        self.is_running = False
        self.current_task_id: Optional[str] = None
        self.orchestrator_url = f"http://{settings.api_host}:{settings.api_port}/api/v1"
        
        # Cancellation tracking
        self._cancelled_tasks: Set[str] = set()
        self._cancel_current_task = False
        
        # Retry configuration
        self.max_retries = DEFAULT_MAX_RETRIES
        self.retry_delay = DEFAULT_RETRY_DELAY
        self.retry_backoff = RETRY_BACKOFF_MULTIPLIER
        
        # Health endpoint
        self.health_port = health_port or self._get_default_health_port()
        self.health_app: Optional[web.Application] = None
        self.health_runner: Optional[web.AppRunner] = None
        
        # Stats for health reporting
        self.stats = {
            "tasks_completed": 0,
            "tasks_failed": 0,
            "tasks_retried": 0,
            "tasks_cancelled": 0,
            "started_at": None,
            "last_task_at": None,
            "current_retry_count": 0,
            "total_task_duration": 0.0,  # seconds
            "avg_task_duration": 0.0,  # seconds
            "tasks_per_minute": 0.0,
        }

        # DB
        self.engine = create_async_engine(settings.database_url, echo=False)
        self.async_session = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

        # Determine primary stream from primary capability and create RedisQueue for it
        primary_capability = self.capabilities[0] if self.capabilities else None
        stream_name = RedisQueue.get_stream_name_for_capability(primary_capability)
        self.queue = RedisQueue(stream_name=stream_name)
        print(f"🔧 Worker will listen to stream: {stream_name}")

        # HTTP client for registration/heartbeats
        self.http_client = httpx.AsyncClient(timeout=10.0)
    
    def _get_default_health_port(self) -> int:
        """Get default health port based on worker type"""
        port_map = {
            "llm": 8081,
            "tool": 8082,
            "rag": 8083,
            "dummy": 8084,
        }
        return port_map.get(self.worker_type, 8085)
    
    def is_task_cancelled(self, task_id: Optional[str] = None) -> bool:
        """
        Check if a task should be cancelled.
        
        Subclasses can call this during long-running operations to check
        if they should abort early.
        """
        check_id = task_id or self.current_task_id
        if check_id and check_id in self._cancelled_tasks:
            return True
        return self._cancel_current_task
    
    def cancel_task(self, task_id: str):
        """Mark a task as cancelled (will be checked during execution)"""
        self._cancelled_tasks.add(task_id)
        if self.current_task_id == task_id:
            self._cancel_current_task = True
            print(f"🚫 Task {task_id[:8]}... marked for cancellation")
    
    def clear_cancellation(self, task_id: str):
        """Clear cancellation flag after task completes"""
        self._cancelled_tasks.discard(task_id)
        if self.current_task_id == task_id:
            self._cancel_current_task = False

    
    async def _setup_health_endpoint(self):
        """Setup HTTP health endpoint with cancel support"""
        self.health_app = web.Application()
        self.health_app.router.add_get("/health", self._health_handler)
        self.health_app.router.add_get("/ready", self._ready_handler)
        self.health_app.router.add_get("/metrics", self._metrics_handler)
        self.health_app.router.add_post("/cancel/{task_id}", self._cancel_handler)
        
        self.health_runner = web.AppRunner(self.health_app)
        await self.health_runner.setup()
        
        try:
            site = web.TCPSite(self.health_runner, "0.0.0.0", self.health_port)
            await site.start()
            print(f"🏥 Health endpoint started on http://0.0.0.0:{self.health_port}/health")
        except OSError as e:
            print(f"⚠️ Could not start health endpoint on port {self.health_port}: {e}")
    
    async def _cancel_handler(self, request: web.Request) -> web.Response:
        """Handle task cancellation request"""
        task_id = request.match_info.get('task_id')
        if not task_id:
            return web.json_response({"error": "task_id required"}, status=400)
        
        self.cancel_task(task_id)
        self.stats["tasks_cancelled"] = self.stats.get("tasks_cancelled", 0) + 1
        
        return web.json_response({
            "cancelled": True,
            "task_id": task_id,
            "worker_id": self.worker_id,
            "current_task": self.current_task_id,
            "is_current": self.current_task_id == task_id,
        })
    
    async def _health_handler(self, request: web.Request) -> web.Response:
        """Health check endpoint"""
        health_status = await self.check_health()
        status_code = 200 if health_status["healthy"] else 503
        # Serialize datetimes to ISO format
        return web.json_response(health_status, status=status_code, dumps=self._json_serialize)
    
    def _json_serialize(self, obj):
        """JSON serializer that handles datetime objects"""
        import json
        def default(o):
            if isinstance(o, datetime):
                return o.isoformat()
            raise TypeError(f'Object of type {o.__class__.__name__} is not JSON serializable')
        return json.dumps(obj, default=default)
    
    async def _ready_handler(self, request: web.Request) -> web.Response:
        """Readiness check endpoint"""
        ready = self.is_running and await self.is_ready()
        return web.json_response(
            {"ready": ready, "worker_id": self.worker_id},
            status=200 if ready else 503
        )
    
    async def _metrics_handler(self, request: web.Request) -> web.Response:
        """Prometheus-style metrics endpoint"""
        uptime = 0
        if self.stats["started_at"]:
            uptime = (datetime.utcnow() - self.stats["started_at"]).total_seconds()
        
        # Calculate tasks/minute if we have uptime
        tasks_per_min = 0.0
        if uptime > 0:
            tasks_per_min = (self.stats["tasks_completed"] / uptime) * 60
        
        metrics = [
            f'# HELP worker_tasks_completed Total tasks completed',
            f'# TYPE worker_tasks_completed counter',
            f'worker_tasks_completed{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {self.stats["tasks_completed"]}',
            f'# HELP worker_tasks_failed Total tasks failed',
            f'# TYPE worker_tasks_failed counter',
            f'worker_tasks_failed{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {self.stats["tasks_failed"]}',
            f'# HELP worker_tasks_retried Total task retries',
            f'# TYPE worker_tasks_retried counter',
            f'worker_tasks_retried{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {self.stats["tasks_retried"]}',
            f'# HELP worker_uptime_seconds Worker uptime in seconds',
            f'# TYPE worker_uptime_seconds gauge',
            f'worker_uptime_seconds{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {uptime:.2f}',
            f'# HELP worker_busy Is worker currently processing a task',
            f'# TYPE worker_busy gauge',
            f'worker_busy{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {1 if self.current_task_id else 0}',
            f'# HELP worker_avg_task_duration_seconds Average task duration',
            f'# TYPE worker_avg_task_duration_seconds gauge',
            f'worker_avg_task_duration_seconds{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {self.stats["avg_task_duration"]:.2f}',
            f'# HELP worker_tasks_per_minute Task throughput',
            f'# TYPE worker_tasks_per_minute gauge',
            f'worker_tasks_per_minute{{worker_type="{self.worker_type}",worker_id="{self.worker_id}"}} {tasks_per_min:.2f}',
        ]
        return web.Response(text="\n".join(metrics), content_type="text/plain")
    
    async def check_health(self) -> Dict[str, Any]:
        """Override in subclass for custom health checks"""
        return {
            "healthy": self.is_running,
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "status": "busy" if self.current_task_id else "idle",
            "current_task": self.current_task_id,
            "stats": self.stats,
        }
    
    async def is_ready(self) -> bool:
        """Override in subclass for custom readiness checks"""
        return True

    async def start(self):
        if STRUCTURED_LOGGING:
            logger.info("worker_starting", worker_id=self.worker_id, worker_type=self.worker_type)
        else:
            print(f"🤖 Worker {self.worker_id} ({self.worker_type}) starting...")
        
        self.stats["started_at"] = datetime.utcnow()
        
        await self.queue.connect()
        await self._register()
        await self._setup_health_endpoint()
        self.is_running = True
        
        if STRUCTURED_LOGGING:
            logger.info("worker_ready", worker_id=self.worker_id, stream=self.queue.stream_name)
        else:
            print(f"✅ Worker {self.worker_id} ready and listening for tasks...")
        
        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        try:
            while self.is_running:
                await self._process_cycle()
        except KeyboardInterrupt:
            if STRUCTURED_LOGGING:
                logger.info("worker_shutdown_signal", worker_id=self.worker_id)
            else:
                print(f"\n🛑 Worker {self.worker_id} received shutdown signal")
        finally:
            heartbeat_task.cancel()
            await self.shutdown()

    async def _register(self):
        try:
            resp = await self.http_client.post(
                f"{self.orchestrator_url}/workers/register",
                json={
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "capabilities": {"task_types": self.capabilities, "max_concurrent": 1, **self.get_additional_capabilities()},
                },
            )
            resp.raise_for_status()
            if STRUCTURED_LOGGING:
                logger.info("worker_registered", worker_id=self.worker_id, worker_type=self.worker_type)
            else:
                print("✅ Registered with orchestrator")
        except Exception as e:
            if STRUCTURED_LOGGING:
                logger.warning("worker_registration_failed", worker_id=self.worker_id, error=str(e))
            else:
                print(f"⚠️ Failed to register with orchestrator: {e}")

    async def _heartbeat_loop(self):
        while self.is_running:
            try:
                status = "BUSY" if self.current_task_id else "IDLE"
                resp = await self.http_client.post(
                    f"{self.orchestrator_url}/workers/{self.worker_id}/heartbeat",
                    json={"status": status, "current_task_id": self.current_task_id},
                )
                resp.raise_for_status()
                if self.current_task_id:
                    print(f"💓 Heartbeat sent (status: {status}, task: {self.current_task_id[:8]}...)")
            except Exception as e:
                print(f"⚠️ Heartbeat failed: {e}")
            await asyncio.sleep(10)

    async def _process_cycle(self):
        try:
            task_data = await self.queue.pull_task(self.worker_id, block=5000)
            if not task_data:
                return

            task_id = task_data["task_id"]
            message_id = task_data["message_id"]
            required_capability = task_data.get("required_capability", "")

            # Verify capability (guardrail; proper routing should send to correct stream)
            if required_capability and required_capability not in self.capabilities:
                error_msg = f"Task requires capability '{required_capability}' but worker only has {self.capabilities}"
                print(f"❌ Task {task_id}: {error_msg}. Marking as FAILED.")
                
                # Mark task as FAILED instead of silently dropping
                await self._update_task_result(
                    task_id=task_id,
                    status=TaskStatus.FAILED,
                    error=error_msg,
                    completed_at=datetime.utcnow()
                )
                await self._report_completion_remote(
                    task_id=task_id,
                    payload={"success": False, "error": error_msg, "output_data": {}}
                )
                await self.queue.ack_task(message_id)
                return

            # Check if task was already cancelled
            if self.is_task_cancelled(task_id):
                print(f"🚫 Task {task_id} was cancelled before execution")
                await self._handle_cancelled_task(task_id, message_id)
                return

            self.current_task_id = task_id
            print("\n" + "=" * 60)
            print(f"🎯 Worker {self.worker_id} ({self.worker_type}) processing task {task_id}")
            if required_capability:
                print(f"   Required capability: {required_capability}")
            print("=" * 60)

            # mark RUNNING (local best-effort)
            await self._update_task_status(task_id=task_id, status=TaskStatus.RUNNING, started_at=datetime.utcnow(), assigned_worker_id=self.worker_id)

            # Execute with retry logic
            result = None
            last_error = None
            retry_count = 0
            task_start_time = datetime.utcnow()
            was_cancelled = False
            
            while retry_count <= self.max_retries:
                try:
                    # Check cancellation before retry wait
                    if self.is_task_cancelled(task_id):
                        was_cancelled = True
                        break
                    
                    if retry_count > 0:
                        # Exponential backoff with ceiling
                        delay = min(
                            self.retry_delay * (self.retry_backoff ** (retry_count - 1)),
                            RETRY_MAX_DELAY
                        )
                        print(f"🔄 Retry {retry_count}/{self.max_retries} for task {task_id} (waiting {delay:.1f}s)")
                        self.stats["tasks_retried"] += 1
                        await asyncio.sleep(delay)
                    
                    # Check cancellation after wait
                    if self.is_task_cancelled(task_id):
                        was_cancelled = True
                        break
                    
                    self.stats["current_retry_count"] = retry_count
                    result = await self.execute(task_data)
                    
                    # Check cancellation after execution
                    if self.is_task_cancelled(task_id):
                        was_cancelled = True
                        break
                    
                    # Check if result indicates success
                    if result.get("status") != "error" or not self._is_retryable_error(result.get("error", "")):
                        break
                    
                    last_error = result.get("error", "Unknown error")
                    print(f"⚠️ Task returned error (retryable): {last_error}")
                    
                except Exception as e:
                    last_error = str(e)
                    if not self._is_retryable_error(last_error):
                        print(f"❌ Non-retryable error: {last_error}")
                        break
                    print(f"⚠️ Retryable exception: {last_error}")
                
                retry_count += 1
            
            self.stats["current_retry_count"] = 0
            self.stats["last_task_at"] = datetime.utcnow()
            
            # Track task timing
            task_duration = (datetime.utcnow() - task_start_time).total_seconds()
            self.stats["total_task_duration"] += task_duration
            
            # Determine final outcome
            if result and result.get("status") != "error":
                payload = {"success": True, "result": result, "output_data": result.get("output_data", result)}
                await self._report_completion_remote(task_id=task_id, payload=payload)
                await self._update_task_result(task_id=task_id, status=TaskStatus.COMPLETED, result=result, completed_at=datetime.utcnow())
                await self._increment_worker_stats(completed=True)
                self.stats["tasks_completed"] += 1
                # Update average task duration
                if self.stats["tasks_completed"] > 0:
                    self.stats["avg_task_duration"] = self.stats["total_task_duration"] / self.stats["tasks_completed"]
                print(f"✅ Task {task_id} completed successfully in {task_duration:.2f}s" + (f" (after {retry_count} retries)" if retry_count > 0 else ""))
            elif was_cancelled:
                # Task was cancelled during execution
                await self._handle_cancelled_task(task_id, message_id)
                return
            else:
                error_msg = last_error or (result.get("error") if result else "Unknown error")
                print(f"❌ Task {task_id} failed after {retry_count} retries: {error_msg}")
                payload = {
                    "success": False,
                    "result": {},
                    "output_data": {},
                    "error": error_msg,
                    "self_correction": {
                        "suggestion": "Re-plan with an alternate approach (e.g., try web_search or adjust the tool inputs).",
                        "retry_recommended": True,
                        "attempts": retry_count,
                    },
                }
                await self._report_completion_remote(task_id=task_id, payload=payload)
                await self._update_task_result(task_id=task_id, status=TaskStatus.FAILED, error=error_msg, completed_at=datetime.utcnow())
                await self._increment_worker_stats(completed=False)
                self.stats["tasks_failed"] += 1

            # Clear cancellation flag
            self.clear_cancellation(task_id)
            
            # ACK redis message
            try:
                await self.queue.ack_task(message_id)
            except Exception as e:
                print(f"⚠️ Failed to ack task in Redis: {e}")

            self.current_task_id = None

        except Exception as e:
            print(f"❌ Error in processing cycle: {e}")
            self.current_task_id = None
            await asyncio.sleep(1)

    async def _handle_cancelled_task(self, task_id: str, message_id: str):
        """Handle a cancelled task - clean up and report"""
        print(f"🚫 Task {task_id} cancelled")
        
        # Mark as failed with cancellation reason
        await self._update_task_result(
            task_id=task_id,
            status=TaskStatus.FAILED,
            error="Task cancelled by user",
            completed_at=datetime.utcnow()
        )
        
        # Report to orchestrator
        await self._report_completion_remote(
            task_id=task_id,
            payload={
                "success": False,
                "cancelled": True,
                "error": "Task cancelled by user",
                "output_data": {}
            }
        )
        
        # Update stats
        self.stats["tasks_cancelled"] = self.stats.get("tasks_cancelled", 0) + 1
        
        # Clear cancellation and ack
        self.clear_cancellation(task_id)
        try:
            await self.queue.ack_task(message_id)
        except Exception as e:
            print(f"⚠️ Failed to ack cancelled task: {e}")
        
        self.current_task_id = None
    
    def _is_retryable_error(self, error: str) -> bool:
        """Determine if an error is retryable"""
        retryable_patterns = [
            "connection",
            "timeout",
            "unavailable",
            "503",
            "502",
            "504",
            "temporarily",
            "overloaded",
            "rate limit",
            "ECONNREFUSED",
            "ETIMEDOUT",
            "model not found",  # Ollama may need time to load
        ]
        error_lower = error.lower()
        return any(pattern in error_lower for pattern in retryable_patterns)

    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        # default - override in subclass
        await asyncio.sleep(1)
        return {"status": "success", "worker_id": self.worker_id, "output_data": {"echo": task_data.get("input_data")}}

    def get_additional_capabilities(self) -> Dict[str, Any]:
        return {}

    async def _report_completion_remote(self, task_id: str, payload: Dict[str, Any]):
        try:
            resp = await self.http_client.post(f"{self.orchestrator_url}/tasks/{task_id}/complete", json=payload, timeout=15.0)
            resp.raise_for_status()
            print(f"📣 Reported completion to orchestrator for task {task_id}")
        except Exception as e:
            print(f"⚠️ Failed to report completion to orchestrator for task {task_id}: {e}")

    async def _update_task_status(self, task_id: str, status: TaskStatus, started_at: Optional[datetime] = None, assigned_worker_id: Optional[str] = None):
        async with self.async_session() as session:
            values = {"status": status}
            if started_at:
                values["started_at"] = started_at
                values["assigned_at"] = started_at

            # assigned_worker_id: try to store as UUID else store None to avoid DB errors
            if assigned_worker_id:
                try:
                    values["assigned_worker_id"] = uuid.UUID(assigned_worker_id)
                except Exception:
                    # DB expects UUID — leave null to avoid invalid input
                    values["assigned_worker_id"] = None

            stmt = update(Task).where(Task.id == uuid.UUID(task_id)).values(**values)
            await session.execute(stmt)
            await session.commit()

    async def _update_task_result(self, task_id: str, status: TaskStatus, result: Optional[Dict[str, Any]] = None, error: Optional[str] = None, completed_at: Optional[datetime] = None):
        async with self.async_session() as session:
            values = {"status": status}
            if result is not None:
                values["result"] = result
            if error:
                values["error"] = error
            if completed_at:
                values["completed_at"] = completed_at
            stmt = update(Task).where(Task.id == uuid.UUID(task_id)).values(**values)
            await session.execute(stmt)
            await session.commit()

    async def _increment_worker_stats(self, completed: bool):
        # optional: increments worker counters in DB if Worker model exists
        try:
            from orchestrator.db.models import Worker
        except Exception:
            return

        async with self.async_session() as session:
            if completed:
                stmt = update(Worker).where(Worker.worker_id == self.worker_id).values(total_tasks_completed=Worker.total_tasks_completed + 1)
            else:
                stmt = update(Worker).where(Worker.worker_id == self.worker_id).values(total_tasks_failed=Worker.total_tasks_failed + 1)
            await session.execute(stmt)
            await session.commit()

    async def shutdown(self):
        print(f"🛑 Worker {self.worker_id} shutting down...")
        self.is_running = False
        
        # Cleanup health endpoint
        if self.health_runner:
            await self.health_runner.cleanup()
        
        try:
            await self.http_client.delete(f"{self.orchestrator_url}/workers/{self.worker_id}")
            print("✅ Deregistered from orchestrator")
        except Exception as e:
            print(f"⚠️ Failed to deregister: {e}")
        await self.http_client.aclose()
        await self.queue.disconnect()
        await self.engine.dispose()
        print(f"✅ Worker {self.worker_id} shutdown complete")
