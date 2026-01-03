"""
Admin API Routes - System administration and maintenance

Provides endpoints for:
- Task/workflow repair and cleanup
- System statistics
- Worker management
- Queue management
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, func
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta

from orchestrator.db.database import get_db
from orchestrator.db.models import (
    Task, TaskStatus, TaskDependency,
    Workflow, WorkflowStatus,
    Worker, WorkerStatus
)
from orchestrator.messaging.redis_queue import redis_queue

router = APIRouter(prefix="/admin", tags=["admin"])


# ==================== Models ====================

class RepairResult(BaseModel):
    stuck_tasks_fixed: int = 0
    orphaned_tasks_reset: int = 0
    failed_parents_propagated: int = 0
    workflows_updated: int = 0
    errors: List[str] = []


class ClearResult(BaseModel):
    workflows_deleted: int = 0
    tasks_deleted: int = 0
    errors: List[str] = []


class SystemStats(BaseModel):
    workflows: Dict[str, Any]
    tasks: Dict[str, Any]
    workers: Dict[str, Any]
    queue: Dict[str, Any]


# ==================== Repair Endpoints ====================

@router.post("/repair", response_model=RepairResult)
async def repair_stuck_tasks(
    max_runtime_minutes: int = Query(default=60, description="Mark RUNNING tasks older than this as ORPHANED"),
    db: AsyncSession = Depends(get_db)
):
    """
    Repair stuck tasks and workflows:
    - Mark long-running RUNNING tasks as ORPHANED
    - Fail children whose parents failed
    - Recalculate workflow status
    """
    max_runtime = timedelta(minutes=max_runtime_minutes)
    cutoff = datetime.utcnow() - max_runtime
    
    # 1. Mark long-running tasks as ORPHANED
    orphaned_count = 0
    stmt = select(Task).where(
        Task.status == TaskStatus.RUNNING,
        Task.started_at != None,  # noqa: E711
        Task.started_at < cutoff
    )
    res = await db.execute(stmt)
    tasks = res.scalars().all()
    for t in tasks:
        t.status = TaskStatus.ORPHANED
        t.error = f"Marked ORPHANED by admin API after {max_runtime_minutes} minutes"
        t.assigned_worker_id = None
        orphaned_count += 1
    
    # 2. Fail children of failed parents
    failed_children = 0
    stmt = select(Task).where(Task.status.in_([TaskStatus.PENDING, TaskStatus.ORPHANED]))
    res = await db.execute(stmt)
    pending_tasks = res.scalars().all()
    
    for t in pending_tasks:
        dep_res = await db.execute(select(TaskDependency).where(TaskDependency.child_id == t.id))
        deps = dep_res.scalars().all()
        if not deps:
            continue
        parent_ids = [d.parent_id for d in deps]
        parents_res = await db.execute(select(Task).where(Task.id.in_(parent_ids)))
        parents = parents_res.scalars().all()
        if any(p.status == TaskStatus.FAILED for p in parents):
            t.status = TaskStatus.FAILED
            t.error = "Failed because parent task failed"
            failed_children += 1
    
    # 3. Recalculate workflow status
    workflows_updated = 0
    wf_res = await db.execute(select(Workflow).where(Workflow.status == WorkflowStatus.RUNNING))
    workflows = wf_res.scalars().all()
    
    for wf in workflows:
        tasks_res = await db.execute(select(Task).where(Task.workflow_id == wf.id))
        wf_tasks = tasks_res.scalars().all()
        if not wf_tasks:
            continue
        all_terminal = all(t.status in [TaskStatus.COMPLETED, TaskStatus.FAILED] for t in wf_tasks)
        if all_terminal:
            any_failed = any(t.status == TaskStatus.FAILED for t in wf_tasks)
            wf.status = WorkflowStatus.FAILED if any_failed else WorkflowStatus.COMPLETED
            workflows_updated += 1
    
    await db.commit()
    
    return RepairResult(
        stuck_tasks_fixed=orphaned_count,
        orphaned_tasks_reset=orphaned_count,
        failed_parents_propagated=failed_children,
        workflows_updated=workflows_updated,
        errors=[]
    )


@router.post("/clear-completed")
async def clear_completed_tasks(
    older_than_hours: int = Query(default=24, description="Delete completed workflows older than this"),
    db: AsyncSession = Depends(get_db)
):
    """Delete completed workflows and their tasks older than specified hours"""
    cutoff = datetime.utcnow() - timedelta(hours=older_than_hours)
    
    # Find completed workflows older than cutoff
    wf_res = await db.execute(
        select(Workflow).where(
            Workflow.status.in_([WorkflowStatus.COMPLETED, WorkflowStatus.FAILED]),
            Workflow.created_at < cutoff
        )
    )
    workflows = wf_res.scalars().all()
    
    workflow_ids = [wf.id for wf in workflows]
    tasks_deleted = 0
    
    if workflow_ids:
        # Count tasks to be deleted
        count_res = await db.execute(
            select(func.count(Task.id)).where(Task.workflow_id.in_(workflow_ids))
        )
        tasks_deleted = count_res.scalar() or 0
        
        # Delete tasks (cascade should handle this, but be explicit)
        await db.execute(delete(Task).where(Task.workflow_id.in_(workflow_ids)))
        
        # Delete workflows
        await db.execute(delete(Workflow).where(Workflow.id.in_(workflow_ids)))
        
        await db.commit()
    
    return ClearResult(
        tasks_deleted=tasks_deleted,
        workflows_deleted=len(workflow_ids),
        errors=[]
    )


@router.post("/clear-all")
async def clear_all_data(
    confirm: bool = Query(default=False, description="Must be true to confirm deletion"),
    db: AsyncSession = Depends(get_db)
):
    """⚠️ DANGER: Delete ALL workflows and tasks. Requires confirm=true"""
    if not confirm:
        raise HTTPException(status_code=400, detail="Must set confirm=true to delete all data")
    
    # Count before deletion
    wf_count_res = await db.execute(select(func.count(Workflow.id)))
    wf_count = wf_count_res.scalar() or 0
    
    task_count_res = await db.execute(select(func.count(Task.id)))
    task_count = task_count_res.scalar() or 0
    
    # Delete all
    await db.execute(delete(TaskDependency))
    await db.execute(delete(Task))
    await db.execute(delete(Workflow))
    await db.commit()
    
    return ClearResult(
        tasks_deleted=task_count,
        workflows_deleted=wf_count,
        errors=[]
    )


# ==================== Stats Endpoints ====================

@router.get("/stats", response_model=SystemStats)
async def get_system_stats(db: AsyncSession = Depends(get_db)):
    """Get comprehensive system statistics"""
    
    # Workflow stats
    wf_total_res = await db.execute(select(func.count(Workflow.id)))
    wf_total = wf_total_res.scalar() or 0
    
    wf_status_res = await db.execute(
        select(Workflow.status, func.count(Workflow.id)).group_by(Workflow.status)
    )
    wf_status_counts = {row[0].value: row[1] for row in wf_status_res}
    
    # Task stats
    task_total_res = await db.execute(select(func.count(Task.id)))
    task_total = task_total_res.scalar() or 0
    
    task_status_res = await db.execute(
        select(Task.status, func.count(Task.id)).group_by(Task.status)
    )
    task_status_counts = {row[0].value: row[1] for row in task_status_res}
    
    # Worker stats
    worker_total_res = await db.execute(select(func.count(Worker.id)))
    worker_total = worker_total_res.scalar() or 0
    
    worker_status_res = await db.execute(
        select(Worker.status, func.count(Worker.id)).group_by(Worker.status)
    )
    worker_status_counts = {row[0].value: row[1] for row in worker_status_res}
    
    # Queue stats (if Redis connected)
    queue_stats = {}
    try:
        await redis_queue.ensure_connected()
        for capability in ["tasks", "llm", "tool", "rag"]:
            stream_name = f"helixai:{capability}"
            try:
                length = await redis_queue.redis_client.xlen(stream_name)
                queue_stats[stream_name] = {"length": length}
            except:
                queue_stats[stream_name] = {"length": 0}
    except Exception as e:
        queue_stats["error"] = str(e)
    
    return SystemStats(
        workflows={
            "total": wf_total,
            "by_status": wf_status_counts
        },
        tasks={
            "total": task_total,
            "by_status": task_status_counts,
            "by_type": {}  # Could add task type grouping later
        },
        workers={
            "total": worker_total,
            "by_status": worker_status_counts,
            "by_type": {}  # Could add worker type grouping later
        },
        queue={
            "streams": queue_stats,
            "total_pending": sum(q.get("length", 0) for q in queue_stats.values() if isinstance(q, dict) and "length" in q)
        }
    )


# ==================== Worker Management ====================

@router.post("/workers/cleanup-dead")
async def cleanup_dead_workers(
    timeout_seconds: int = Query(default=60, description="Consider workers dead if no heartbeat for this long"),
    db: AsyncSession = Depends(get_db)
):
    """Remove dead workers from the database"""
    cutoff = datetime.utcnow() - timedelta(seconds=timeout_seconds)
    
    # Find dead workers (no heartbeat since cutoff)
    res = await db.execute(
        select(Worker).where(
            (Worker.status == WorkerStatus.DEAD) | 
            (Worker.last_heartbeat < cutoff)
        )
    )
    dead_workers = res.scalars().all()
    worker_ids = [w.worker_id for w in dead_workers]
    
    await db.execute(
        delete(Worker).where(
            (Worker.status == WorkerStatus.DEAD) | 
            (Worker.last_heartbeat < cutoff)
        )
    )
    await db.commit()
    
    return {
        "removed_count": len(worker_ids),
        "removed_worker_ids": worker_ids
    }


@router.post("/workers/{worker_id}/restart")
async def request_worker_restart(worker_id: str, db: AsyncSession = Depends(get_db)):
    """
    Mark a worker for restart (worker should check and restart itself).
    Note: This only works if worker implements restart checking.
    """
    res = await db.execute(select(Worker).where(Worker.worker_id == worker_id))
    worker = res.scalar_one_or_none()
    
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    
    # Mark worker as needing restart (worker would need to check this)
    worker.status = WorkerStatus.DEAD
    await db.commit()
    
    return {
        "worker_id": worker_id,
        "message": "Worker marked for restart. It should reconnect automatically."
    }


# ==================== Queue Management ====================

@router.get("/queue/stats")
async def get_queue_stats():
    """Get Redis queue statistics for all streams"""
    try:
        await redis_queue.ensure_connected()
        
        streams = {}
        total_messages = 0
        for capability in ["tasks", "llm", "tool", "rag", "dummy"]:
            stream_name = f"helixai:{capability}"
            try:
                length = await redis_queue.redis_client.xlen(stream_name)
                # Get pending info
                try:
                    groups_info = await redis_queue.redis_client.xinfo_groups(stream_name)
                    groups_count = len(groups_info) if groups_info else 0
                    pending = sum(g.get("pending", 0) for g in groups_info) if groups_info else 0
                except:
                    groups_count = 0
                    pending = 0
                
                streams[stream_name] = {
                    "length": length,
                    "groups": groups_count,
                    "pending": pending
                }
                total_messages += length
            except Exception as e:
                streams[stream_name] = {"length": 0, "groups": 0, "pending": 0}
        
        return {"streams": streams, "total_messages": total_messages}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Redis error: {e}")


@router.post("/queue/clear/{capability}")
async def clear_queue(
    capability: str,
    confirm: bool = Query(default=False)
):
    """Clear all messages from a specific queue stream"""
    if not confirm:
        raise HTTPException(status_code=400, detail="Must set confirm=true")
    
    stream_name = f"helixai:{capability}"
    
    try:
        await redis_queue.ensure_connected()
        # Get current length before clearing
        length = await redis_queue.redis_client.xlen(stream_name)
        # Delete and recreate stream
        await redis_queue.redis_client.delete(stream_name)
        return {"stream": stream_name, "messages_cleared": length}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to clear queue: {e}")
