"""Periodic metrics collector.

Prometheus counters/histograms are best updated at the point of events (task complete, etc).
Gauges (queue depth, tasks-in-state, active workers/workflows) are best updated periodically.

This collector runs inside the orchestrator process.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Dict, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.settings import settings
from orchestrator.db.models import Task, TaskStatus, Workflow, WorkflowStatus, Worker, WorkerStatus
from orchestrator.messaging.redis_queue import RedisQueue, redis_queue
from orchestrator.monitoring.metrics import QUEUE_DEPTH, TASKS_IN_STATE, WORKERS_ACTIVE, WORKER_HEALTH, WORKFLOWS_ACTIVE


@dataclass
class MetricsCollector:
    interval_seconds: float = float(os.getenv("METRICS_COLLECTOR_INTERVAL", "5"))

    def __post_init__(self):
        self.engine = create_async_engine(settings.database_url, echo=False)
        self.async_session: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        self._last_worker_labels: Dict[Tuple[str, str], None] = {}

    async def start(self, stop_event: asyncio.Event):
        while not stop_event.is_set():
            try:
                await self.collect_once()
            except Exception as e:
                # Avoid crashing orchestrator if metrics collection fails
                print(f"⚠️ MetricsCollector error: {e}")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                pass

    async def stop(self):
        await self.engine.dispose()

    async def collect_once(self):
        await self._collect_db_gauges()
        await self._collect_queue_depth()

    async def _collect_db_gauges(self):
        async with self.async_session() as session:
            # Tasks in each state
            res = await session.execute(
                select(Task.status, func.count(Task.id)).group_by(Task.status)
            )
            counts = {row[0]: row[1] for row in res.all()}
            for status in TaskStatus:
                TASKS_IN_STATE.labels(status=status.value).set(int(counts.get(status, 0)))

            # Active workflows (RUNNING)
            wf_res = await session.execute(
                select(func.count(Workflow.id)).where(Workflow.status == WorkflowStatus.RUNNING)
            )
            WORKFLOWS_ACTIVE.set(int(wf_res.scalar() or 0))

            # Active workers (IDLE/BUSY)
            worker_res = await session.execute(
                select(Worker.worker_type, func.count(Worker.id))
                .where(Worker.status.in_([WorkerStatus.IDLE, WorkerStatus.BUSY]))
                .group_by(Worker.worker_type)
            )
            worker_counts = {row[0]: row[1] for row in worker_res.all()}

            # Set known worker types (do not require full list; we use whatever is present)
            for worker_type, count in worker_counts.items():
                WORKERS_ACTIVE.labels(worker_type=worker_type).set(int(count))

            # Worker health (1=healthy, 0=dead)
            all_workers_res = await session.execute(select(Worker.worker_id, Worker.worker_type, Worker.status))
            workers = all_workers_res.all()

            current_labels: Dict[Tuple[str, str], None] = {}
            for worker_id, worker_type, status in workers:
                key = (worker_id, worker_type)
                current_labels[key] = None
                WORKER_HEALTH.labels(worker_id=worker_id, worker_type=worker_type).set(
                    1 if status in (WorkerStatus.IDLE, WorkerStatus.BUSY) else 0
                )

            # Remove labels for workers that no longer exist
            for key in list(self._last_worker_labels.keys()):
                if key not in current_labels:
                    try:
                        WORKER_HEALTH.remove(*key)
                    except Exception:
                        pass

            self._last_worker_labels = current_labels

    async def _collect_queue_depth(self):
        # Ensure redis is connected and usable
        try:
            await redis_queue.ensure_connected()
        except Exception:
            return

        client = redis_queue.redis_client
        if client is None:
            return

        # Track queue depth for each capability stream we care about
        capabilities = ["default", "llm", "tool", "rag"]
        for cap in capabilities:
            stream = RedisQueue.get_stream_name_for_capability(cap)
            try:
                depth = None

                # Prefer consumer-group lag if available (more representative of queue backlog)
                try:
                    groups = await client.xinfo_groups(stream)
                    group = next((g for g in groups if g.get("name") == "workers"), None)
                    if group is not None:
                        lag = group.get("lag")
                        if isinstance(lag, int):
                            depth = lag
                except Exception:
                    pass

                if depth is None:
                    depth = await client.xlen(stream)
            except Exception:
                continue

            label = "tasks" if cap in ("default", "tasks", "") else cap
            QUEUE_DEPTH.labels(capability=label).set(int(depth))
