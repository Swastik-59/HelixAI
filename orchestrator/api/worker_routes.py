from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
import uuid

from orchestrator.db.database import get_db
from orchestrator.db.models import Worker, WorkerStatus

router = APIRouter()


class RegisterWorkerRequest(BaseModel):
    worker_id: str
    worker_type: str
    capabilities: Optional[Dict[str, Any]] = Field(default_factory=dict)


class RegisterWorkerResponse(BaseModel):
    worker_id: str
    status: str
    registered_at: str


class HeartbeatRequest(BaseModel):
    status: str
    current_task_id: Optional[str] = None


class WorkerResponse(BaseModel):
    id: str
    worker_id: str
    worker_type: str
    status: str
    capabilities: Dict[str, Any]
    current_task_id: Optional[str]
    last_heartbeat: Optional[str]
    registered_at: Optional[str]
    total_tasks_completed: int
    total_tasks_failed: int


@router.post("/workers/register")
async def register_worker(
    request: RegisterWorkerRequest,
    db: AsyncSession = Depends(get_db)
):
    """Register a new worker or reactivate existing one"""
    
    # Check if worker already exists
    result = await db.execute(
        select(Worker).where(Worker.worker_id == request.worker_id)
    )
    existing_worker = result.scalar_one_or_none()
    
    if existing_worker:
        # Reactivate existing worker
        existing_worker.status = WorkerStatus.IDLE
        existing_worker.last_heartbeat = datetime.utcnow()
        existing_worker.current_task_id = None
        await db.commit()
        
        print(f"✅ Reactivated worker: {request.worker_id}")
        
        return {
            "worker_id": existing_worker.worker_id,
            "status": existing_worker.status.value,
            "registered_at": existing_worker.registered_at.isoformat()
        }
    
    # Create new worker
    worker = Worker(
        worker_id=request.worker_id,
        worker_type=request.worker_type,
        status=WorkerStatus.IDLE,
        capabilities=request.capabilities,
        last_heartbeat=datetime.utcnow()
    )
    
    db.add(worker)
    await db.commit()
    await db.refresh(worker)
    
    print(f"✅ Registered new worker: {request.worker_id}")
    
    return {
        "worker_id": worker.worker_id,
        "status": worker.status.value,
        "registered_at": worker.registered_at.isoformat()
    }


@router.post("/workers/{worker_id}/heartbeat")
async def worker_heartbeat(
    worker_id: str,
    request: HeartbeatRequest,
    db: AsyncSession = Depends(get_db)
):
    """Receive heartbeat from worker"""
    
    result = await db.execute(
        select(Worker).where(Worker.worker_id == worker_id)
    )
    worker = result.scalar_one_or_none()
    
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    
    # Update heartbeat
    worker.last_heartbeat = datetime.utcnow()
    worker.status = WorkerStatus(request.status)
    
    if request.current_task_id:
        worker.current_task_id = uuid.UUID(request.current_task_id)
    else:
        worker.current_task_id = None
    
    await db.commit()
    
    return {"status": "ok", "message": "Heartbeat received"}


@router.get("/workers")
async def list_workers(
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """List all workers"""
    
    query = select(Worker)
    
    if status:
        try:
            worker_status = WorkerStatus(status)
            query = query.where(Worker.status == worker_status)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
    
    result = await db.execute(query.order_by(Worker.registered_at.desc()))
    workers = result.scalars().all()
    
    return {
        "workers": [worker.to_dict() for worker in workers],
        "total": len(workers)
    }


@router.get("/workers/{worker_id}")
async def get_worker(
    worker_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get worker details"""
    
    result = await db.execute(
        select(Worker).where(Worker.worker_id == worker_id)
    )
    worker = result.scalar_one_or_none()
    
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    
    return worker.to_dict()


@router.get("/workers/health/stats")
async def get_worker_health_stats(db: AsyncSession = Depends(get_db)):
    """Get overall worker health statistics"""
    
    # Count workers by status
    result = await db.execute(
        select(
            Worker.status,
            func.count(Worker.id).label("count")
        ).group_by(Worker.status)
    )
    
    status_counts = {row.status.value: row.count for row in result}
    
    # Get total workers
    total_result = await db.execute(select(func.count(Worker.id)))
    total_workers = total_result.scalar()
    
    # Get workers not seen in last 30 seconds (potentially dead)
    threshold = datetime.utcnow() - timedelta(seconds=30)
    stale_result = await db.execute(
        select(func.count(Worker.id)).where(
            Worker.last_heartbeat < threshold,
            Worker.status != WorkerStatus.DEAD
        )
    )
    stale_workers = stale_result.scalar()
    
    return {
        "total_workers": total_workers,
        "status_breakdown": status_counts,
        "potentially_dead": stale_workers,
        "healthy": status_counts.get("idle", 0) + status_counts.get("busy", 0)
    }


@router.delete("/workers/{worker_id}")
async def deregister_worker(
    worker_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Deregister a worker (graceful shutdown)"""
    
    result = await db.execute(
        select(Worker).where(Worker.worker_id == worker_id)
    )
    worker = result.scalar_one_or_none()
    
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    
    worker.status = WorkerStatus.DEAD
    await db.commit()
    
    print(f"🛑 Deregistered worker: {worker_id}")
    
    return {"status": "deregistered", "worker_id": worker_id}