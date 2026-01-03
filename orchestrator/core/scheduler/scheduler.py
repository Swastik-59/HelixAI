# orchestrator/core/scheduler/scheduler.py
import asyncio
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import Task, TaskStatus, TaskDependency
from orchestrator.messaging.redis_queue import redis_queue, RedisQueue

SCHEDULER_INTERVAL_SECONDS = 5


async def _task_has_unfinished_parents(session: AsyncSession, task_id):
    # This check is now redundant, the logic is in complete_task
    # but we keep it as a safeguard.
    stmt = (
        select(TaskDependency)
        .where(TaskDependency.child_id == task_id)
        .join(Task, TaskDependency.parent_id == Task.id)
        .where(Task.status != TaskStatus.COMPLETED)
        .limit(1)
    )
    res = await session.execute(stmt)
    return res.first() is not None


async def enqueue_task_to_redis(session: AsyncSession, task: Task) -> bool:
    payload = {
        "workflow_id": str(task.workflow_id),
        "task_id": str(task.id),
        "task_type": task.task_type,
        "input_data": task.input_data or {},
        "step_number": task.step_number,
        "required_capability": task.required_capability,
    }

    # Choose stream based on capability
    stream_name = RedisQueue.get_stream_name_for_capability(task.required_capability)
    try:
        # Use the global redis_queue instance but override stream when pushing
        await redis_queue.push_task(task_id=str(task.id), task_data=payload, stream_override=stream_name)
    except Exception as e:
        print(f"❌ scheduler: failed to push task {task.id} to redis: {e}")
        return False

    # Update status to QUEUED
    stmt = update(Task).where(Task.id == task.id).values(status=TaskStatus.QUEUED)
    await session.execute(stmt)
    await session.commit()
    return True


async def scheduler_once(session: AsyncSession) -> int:
    """
    Process PENDING/ORPHANED tasks, enqueue independent ones in parallel
    """
    enqueued = 0
    # Process both PENDING and ORPHANED tasks (orphaned tasks are re-queued after worker death)
    from sqlalchemy import or_
    stmt = select(Task).where(or_(Task.status == TaskStatus.PENDING, Task.status == TaskStatus.ORPHANED))
    res = await session.execute(stmt)
    tasks = res.scalars().all()

    if tasks:
        print(f"⏱️ Scheduler checking {len(tasks)} PENDING/ORPHANED tasks...")

    # Separate tasks into ready and blocked
    ready_tasks = []
    for t in tasks:
        has_unfinished = await _task_has_unfinished_parents(session, t.id)
        if has_unfinished:
            print(f"⏱️  Task {str(t.id)[:8]} skipped (has unfinished parents)")
            continue
        ready_tasks.append(t)
    
    if not ready_tasks:
        return 0
    
    print(f"⏱️  Found {len(ready_tasks)} tasks ready to enqueue - processing in parallel")
    
    # Enqueue all ready tasks in parallel
    enqueue_results = await asyncio.gather(
        *[enqueue_task_to_redis(session, t) for t in ready_tasks],
        return_exceptions=True
    )
    
    for t, success in zip(ready_tasks, enqueue_results):
        if isinstance(success, Exception):
            print(f"⏱️  ❌ Task {str(t.id)[:8]} enqueue failed: {success}")
        elif success:
            enqueued += 1
            print(f"⏱️  ✅ Task {str(t.id)[:8]} enqueued to {t.required_capability} stream")
    
    return enqueued


async def scheduler_loop(stop_event: asyncio.Event):
    print("⏱️ Starting scheduler loop")
    # ensure connection for default instance (some callers rely on this)
    await redis_queue.connect()
    try:
        while not stop_event.is_set():
            async with AsyncSessionLocal() as session:
                try:
                    n = await scheduler_once(session)
                    if n:
                        print(f"⏱️ Enqueued {n} pending tasks")
                except Exception as e:
                    print(f"❌ Error in scheduler loop: {e}")
            # Use try/except for TimeoutError - this is expected behavior
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=SCHEDULER_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                # Normal timeout, continue the loop
                pass
    except asyncio.CancelledError:
        print("⏱️ Scheduler loop cancelled")
    finally:
        print("⏱️ Scheduler loop stopped")
