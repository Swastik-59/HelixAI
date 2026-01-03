import asyncio
from datetime import datetime
from sqlalchemy import update, select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from orchestrator.db.database import AsyncSessionLocal  
from orchestrator.db.models import Task, TaskStatus  
from orchestrator.messaging.redis_queue import redis_queue  

# Configurable values
REQUEUE_INTERVAL_SECONDS = 10     # how often loop runs
MAX_RETRY_COUNT = 3               # max attempts before giving up
RETRY_BACKOFF_SECONDS = 2         # optional backoff multiplier (simple linear backoff)


async def requeue_orphaned_tasks_once(session: AsyncSession) -> int:
    """
    Find ORPHANED tasks (or tasks stuck in RUNNING with old started_at)
    and requeue them (set to QUEUED and push to Redis).
    Returns number of tasks requeued.
    """
    requeued = 0

    # Query tasks marked ORPHANED or RUNNING but old (optional)
    stmt = select(Task).where(
        (Task.status == TaskStatus.RETRYING) | (Task.status == TaskStatus.FAILED) | (Task.status == TaskStatus.QUEUED) | (Task.status == TaskStatus.PENDING) | (Task.status == TaskStatus.RUNNING) | (Task.status == TaskStatus.COMPLETED)
    )
    # NOTE: above broad select intentionally safe; we will filter rows below
    result = await session.execute(stmt)
    rows = result.scalars().all()

    for t in rows:
        # Only act on ORPHANED OR on tasks that are RUNNING but have no active worker
        # We assume you mark ORPHANED elsewhere when worker dies; let's preferentially requeue ORPHANED
        # We'll treat tasks with status == 'orphaned' as requeue candidates.
        try:
            status_val = t.status.value if hasattr(t.status, "value") else str(t.status)
        except Exception:
            status_val = str(t.status)

        # If column name for ORPHANED differs, adapt. We'll check string to be safe.
        is_orphaned = status_val.lower() == "orphaned"
        if not is_orphaned:
            # skip non-orphaned here (we requeue only orphaned)
            continue

        # Skip if too many retries
        if (t.retry_count or 0) >= MAX_RETRY_COUNT:
            # optionally mark failed permanently or leave as is
            continue

        # Prepare payload to push to redis
        payload = {
            "workflow_id": str(t.workflow_id),
            "task_type": t.task_type,
            "input_data": t.input_data or {},
            "created_at": datetime.utcnow().isoformat()
        }

        # Push to Redis
        try:
            stream = redis_queue.get_stream_name_for_capability(t.required_capability)
            await redis_queue.push_task(task_id=str(t.id), task_data=payload, stream_override=stream)
        except Exception as e:
            # if push fails, skip and try later
            print(f"❌ requeue: failed to push task {t.id} to redis: {e}")
            continue

        # Update DB: set status back to QUEUED, increment retry_count
        upd_stmt = (
            update(Task)
            .where(Task.id == t.id)
            .values(
                status=TaskStatus.QUEUED,
                retry_count=(t.retry_count or 0) + 1
            )
        )
        await session.execute(upd_stmt)
        requeued += 1

    if requeued > 0:
        await session.commit()

    return requeued


async def requeue_orphaned_tasks_loop(stop_event: asyncio.Event):
    """Background loop — uses its own DB sessions."""
    print("🔁 Starting orphaned-task requeue loop")
    try:
        while not stop_event.is_set():
            async with AsyncSessionLocal() as session:
                try:
                    n = await requeue_orphaned_tasks_once(session)
                    if n:
                        print(f"🔁 Requeued {n} orphaned tasks")
                except Exception as e:
                    print(f"❌ Error in requeue loop: {e}")
            # Use try/except for TimeoutError - this is expected behavior
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=REQUEUE_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                # Normal timeout, continue the loop
                pass
    except asyncio.CancelledError:
        print("🔁 Requeue loop cancelled")
    finally:
        print("🔁 Requeue loop stopped")
