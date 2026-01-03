# orchestrator/api/routes.py
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from datetime import datetime
import uuid
import asyncio

from orchestrator.db.database import get_db
from orchestrator.db.models import (
    Workflow,
    Task,
    TaskDependency,
    WorkflowStatus,
    TaskStatus,
)
from orchestrator.messaging.redis_queue import redis_queue
from orchestrator.core.workflow_graph import build_and_validate_dag, DAGValidationError
from orchestrator.monitoring import track_task_completion, track_llm_tokens, track_llm_generation
from orchestrator.monitoring.metrics import WORKFLOWS_TOTAL, WORKFLOW_DURATION
from orchestrator.core.self_correction import (
    analyze_failure,
    create_recovery_plan,
    evaluate_output_quality,
)
from orchestrator.api.websocket_routes import broadcast_task_update

router = APIRouter()


# ==================== Helper Functions ====================

async def _create_recovery_tasks(
    db: AsyncSession,
    workflow_id: uuid.UUID,
    recovery_steps: List[Dict[str, Any]],
    base_step_number: int,
) -> List[Task]:
    """
    Create recovery tasks from a recovery plan.
    Returns list of created Task objects.
    """
    created_tasks = []
    step_id_to_task_uuid = {}
    
    # First pass: create all tasks
    for step in recovery_steps:
        step_id = step.get("id", len(created_tasks) + 1)
        task_type = step.get("task_type", "llm")
        input_data = step.get("input_data", {})
        required_capability = step.get("required_capability", task_type)
        
        # Normalize tool names to "tool" capability
        TOOL_NAMES = {"web_search", "web_scraper", "calculator", "code_executor", 
                      "file_reader", "file_writer", "file_editor", "shell_command", 
                      "shell", "extract_training_data"}
        if required_capability in TOOL_NAMES:
            required_capability = "tool"
            task_type = "tool"
        
        # Store depends_on for later
        depends_on = step.get("depends_on", [])
        input_data["depends_on"] = depends_on
        
        new_task = Task(
            workflow_id=workflow_id,
            task_type=task_type,
            required_capability=required_capability,
            input_data=input_data,
            status=TaskStatus.PENDING,
            step_number=base_step_number + step_id,
        )
        
        db.add(new_task)
        await db.flush()  # Get UUID
        
        step_id_to_task_uuid[step_id] = new_task.id
        created_tasks.append(new_task)
    
    # Second pass: create dependencies
    for i, step in enumerate(recovery_steps):
        step_id = step.get("id", i + 1)
        depends_on = step.get("depends_on", [])
        
        if depends_on:
            child_task_id = step_id_to_task_uuid[step_id]
            
            for parent_step_id in depends_on:
                if parent_step_id in step_id_to_task_uuid:
                    parent_task_id = step_id_to_task_uuid[parent_step_id]
                    
                    dep = TaskDependency(
                        parent_id=parent_task_id,
                        child_id=child_task_id,
                    )
                    db.add(dep)
    
    await db.flush()
    return created_tasks


# ==================== Workflows ====================

@router.get("/workflows")
async def list_workflows(db: AsyncSession = Depends(get_db)):
    """List all workflows with task counts"""
    result = await db.execute(select(Workflow).order_by(Workflow.created_at.desc()))
    workflows = result.scalars().all()
    
    workflow_list = []
    for wf in workflows:
        # Get task counts for this workflow
        tasks_res = await db.execute(select(Task).where(Task.workflow_id == wf.id))
        tasks = tasks_res.scalars().all()
        
        task_count = len(tasks)
        completed_count = sum(1 for t in tasks if t.status == TaskStatus.COMPLETED)
        failed_count = sum(1 for t in tasks if t.status == TaskStatus.FAILED)
        
        workflow_list.append({
            "id": str(wf.id),
            "name": wf.name,
            "status": wf.status.value,
            "created_at": wf.created_at.isoformat() if wf.created_at else None,
            "updated_at": wf.updated_at.isoformat() if wf.updated_at else None,
            "task_count": task_count,
            "completed_count": completed_count,
            "failed_count": failed_count,
        })
    
    return {"workflows": workflow_list}


# ==================== Tasks ====================

@router.get("/tasks")
async def list_tasks(workflow_id: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    """List all tasks, optionally filtered by workflow_id"""
    if workflow_id:
        try:
            wf_uuid = uuid.UUID(workflow_id)
            result = await db.execute(
                select(Task).where(Task.workflow_id == wf_uuid).order_by(Task.created_at)
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid workflow_id")
    else:
        result = await db.execute(select(Task).order_by(Task.created_at.desc()).limit(100))
    
    tasks = result.scalars().all()
    return {"tasks": [t.to_dict() for t in tasks]}


class CreateMultiStepRequest(BaseModel):
    name: str
    steps: List[Dict[str, Any]]  # each step must include task_type, optional input_data, optional depends_on (int or list), optional id


class CreateWorkflowRequest(BaseModel):
    name: str
    description: Optional[str] = None


class CreateTaskRequest(BaseModel):
    task_type: str
    input_data: Dict[str, Any] = Field(default_factory=dict)
    required_capability: Optional[str] = None
    depends_on: Optional[List[Any]] = []  


@router.post("/workflows")
async def create_workflow(request: CreateWorkflowRequest, db: AsyncSession = Depends(get_db)):
    """Create an empty workflow"""
    wf = Workflow(
        name=request.name, 
        status=WorkflowStatus.PENDING, 
        workflow_metadata={"description": request.description or ""}
    )
    db.add(wf)
    await db.commit()
    await db.refresh(wf)

    try:
        WORKFLOWS_TOTAL.labels(status="created").inc()
    except Exception:
        pass
    
    return {
        "id": str(wf.id),
        "name": wf.name,
        "status": wf.status.value,
        "description": request.description or "",
        "created_at": wf.created_at.isoformat() if wf.created_at else None,
    }


@router.post("/workflows/create-multi")
async def create_multi_workflow(request: CreateMultiStepRequest, db: AsyncSession = Depends(get_db)):
    # Validate DAG
    try:
        steps, adj = build_and_validate_dag(request.steps)
    except DAGValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # use workflow_metadata (avoid reserved 'metadata' name)
    wf = Workflow(name=request.name, status=WorkflowStatus.PENDING, workflow_metadata={"steps": steps})
    db.add(wf)
    await db.commit()
    await db.refresh(wf)

    try:
        WORKFLOWS_TOTAL.labels(status="created").inc()
    except Exception:
        pass

    # Cache workflow ID before async operations
    wf_id = wf.id

    # Create tasks and dependencies
    # All tasks start as PENDING - scheduler checks parent deps before enqueueing
    id_to_task_uuid = {}
    for s in steps:
        task_type = s.get("task_type")
        required_capability = s.get("required_capability") or task_type
        
        # Normalize tool names to "tool" capability
        TOOL_NAMES = {"web_search", "web_scraper", "calculator", "code_executor", 
                      "file_reader", "file_writer", "file_editor", "shell_command", 
                      "shell", "extract_training_data"}
        if required_capability in TOOL_NAMES:
            required_capability = "tool"
            task_type = "tool"
        
        t = Task(
            workflow_id=wf_id,
            task_type=task_type,
            required_capability=required_capability,
            input_data=s.get("input_data", {}),
            status=TaskStatus.PENDING,
            step_number=s.get("id"),
        )
        db.add(t)
        await db.flush()  # populate t.id
        id_to_task_uuid[s["id"]] = t.id

    await db.commit()

    # Second pass: dependencies (task_dependencies uses actual task UUIDs)
    for s in steps:
        child_uuid = id_to_task_uuid[s["id"]]
        for parent_id in s.get("depends_on", []):
            parent_uuid = id_to_task_uuid[parent_id]
            td = TaskDependency(parent_id=parent_uuid, child_id=child_uuid)
            db.add(td)

    await db.commit()

    # return workflow and task ids
    result = await db.execute(select(Task).where(Task.workflow_id == wf_id))
    tasks = result.scalars().all()
    return {
        "workflow_id": str(wf_id),
        "tasks": [str(t.id) for t in tasks],
    }


@router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: str, db: AsyncSession = Depends(get_db)):
    """Return workflow details and list of tasks"""
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid workflow id")

    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()
    if not wf:
        raise HTTPException(status_code=404, detail="workflow not found")

    tasks_res = await db.execute(select(Task).where(Task.workflow_id == wf.id).order_by(Task.created_at))
    tasks = tasks_res.scalars().all()

    return {
        "id": str(wf.id),
        "name": wf.name,
        "status": wf.status.value,
        "created_at": wf.created_at.isoformat() if wf.created_at else None,
        "updated_at": wf.updated_at.isoformat() if wf.updated_at else None,
        "metadata": wf.workflow_metadata or {},
        "tasks": [t.to_dict() for t in tasks],
    }


@router.get("/workflows/{workflow_id}/tasks")
async def get_workflow_tasks(workflow_id: str, db: AsyncSession = Depends(get_db)):
    """Return tasks for a specific workflow"""
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid workflow id")

    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()
    if not wf:
        raise HTTPException(status_code=404, detail="workflow not found")

    tasks_res = await db.execute(select(Task).where(Task.workflow_id == wf.id).order_by(Task.created_at))
    tasks = tasks_res.scalars().all()

    return {"tasks": [t.to_dict() for t in tasks]}


async def _enqueue_ready_tasks(workflow_id: str, db: AsyncSession) -> dict:
    """
    Internal helper: Enqueue ready tasks for a workflow.
    A task is 'ready' if its status == PENDING and ALL its parents (if any) are COMPLETED.
    """
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        return {"workflow_id": workflow_id, "enqueued_task_ids": [], "error": "invalid workflow id"}

    # fetch pending tasks for this workflow
    res = await db.execute(select(Task).where(Task.workflow_id == wf_uuid, Task.status == TaskStatus.PENDING))
    pending_tasks = res.scalars().all()

    enqueued = []
    for t in pending_tasks:
        # find parents
        dep_res = await db.execute(select(TaskDependency).where(TaskDependency.child_id == t.id))
        parents = dep_res.scalars().all()

        ready = True
        for p in parents:
            ptask_res = await db.execute(select(Task).where(Task.id == p.parent_id))
            ptask = ptask_res.scalar_one_or_none()
            if ptask and ptask.status != TaskStatus.COMPLETED:
                ready = False
                break

        if not ready:
            continue

        # Build payload expected by workers
        payload = {
            "workflow_id": str(t.workflow_id),
            "task_id": str(t.id),
            "task_type": t.task_type,
            "input_data": t.input_data or {},
            "step_number": t.step_number,
            "required_capability": t.required_capability,
        }

        try:
            stream = redis_queue.get_stream_name_for_capability(t.required_capability)
            await redis_queue.push_task(task_id=str(t.id), task_data=payload, stream_override=stream)
            # mark as QUEUED
            await db.execute(update(Task).where(Task.id == t.id).values(status=TaskStatus.QUEUED))
            await db.commit()
            enqueued.append(str(t.id))
        except Exception as e:
            # don't fail entire operation for one push error
            print(f"failed to enqueue task {t.id}: {e}")

    return {"workflow_id": workflow_id, "enqueued_task_ids": enqueued}


@router.post("/workflows/{workflow_id}/enqueue")
async def enqueue_workflow_tasks(workflow_id: str, db: AsyncSession = Depends(get_db)):
    """
    Enqueue ready tasks for a workflow.
    A task is 'ready' if its status == PENDING and ALL its parents (if any) are COMPLETED.
    """
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid workflow id")

    # ensure workflow exists
    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()
    if not wf:
        raise HTTPException(status_code=404, detail="workflow not found")

    return await _enqueue_ready_tasks(workflow_id, db)


@router.post("/workflows/{workflow_id}/run")
async def run_workflow(workflow_id: str, db: AsyncSession = Depends(get_db)):
    """Convenience endpoint: mark workflow RUNNING and enqueue ready tasks"""
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid workflow id")

    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()
    if not wf:
        raise HTTPException(status_code=404, detail="workflow not found")

    try:
        # mark running
        await db.execute(update(Workflow).where(Workflow.id == wf_uuid).values(status=WorkflowStatus.RUNNING))
        await db.commit()

        # enqueue ready tasks using internal helper (avoids HTTPException issues)
        enqueue_resp = await _enqueue_ready_tasks(workflow_id, db)
        return {"workflow_id": workflow_id, "status": "started", "enqueued": enqueue_resp.get("enqueued_task_ids", [])}
    except Exception as e:
        print(f"❌ Error in run_workflow: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/workflows/{workflow_id}/resume")
async def resume_workflow(
    workflow_id: str,
    checkpoint_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """Resume a workflow from a checkpoint"""
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow ID")

    # Get workflow
    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Get checkpoint (latest if not specified)
    from orchestrator.db.models import WorkflowCheckpoint
    
    if checkpoint_id:
        try:
            cp_uuid = uuid.UUID(checkpoint_id)
            res = await db.execute(
                select(WorkflowCheckpoint).where(
                    WorkflowCheckpoint.id == cp_uuid,
                    WorkflowCheckpoint.workflow_id == wf_uuid
                )
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid checkpoint ID")
    else:
        # Get latest checkpoint
        res = await db.execute(
            select(WorkflowCheckpoint)
            .where(WorkflowCheckpoint.workflow_id == wf_uuid)
            .order_by(WorkflowCheckpoint.created_at.desc())
            .limit(1)
        )
    
    checkpoint = res.scalar_one_or_none()
    if not checkpoint:
        raise HTTPException(status_code=404, detail="No checkpoint found for workflow")
    
    if not checkpoint.can_resume:
        raise HTTPException(status_code=400, detail="This checkpoint cannot be resumed")

    try:
        # Restore workflow status
        wf.status = WorkflowStatus.RUNNING
        
        # Restore tasks from checkpoint
        tasks_snapshot = checkpoint.tasks_snapshot
        
        for task_data in tasks_snapshot:
            task_id = uuid.UUID(task_data["task_id"])
            
            # Update task status
            await db.execute(
                update(Task)
                .where(Task.id == task_id)
                .values(
                    status=TaskStatus[task_data["status"]],
                    output_data=task_data.get("output_data", {})
                )
            )
        
        await db.commit()
        
        # Enqueue ready tasks
        enqueue_resp = await _enqueue_ready_tasks(workflow_id, db)
        
        return {
            "workflow_id": workflow_id,
            "checkpoint_id": str(checkpoint.id),
            "status": "resumed",
            "enqueued": enqueue_resp.get("enqueued_task_ids", []),
            "message": f"Workflow resumed from checkpoint at step {checkpoint.last_completed_step or 0}"
        }
    
    except Exception as e:
        await db.rollback()
        print(f"❌ Error resuming workflow: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, db: AsyncSession = Depends(get_db)):
    try:
        t_uuid = uuid.UUID(task_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid task id")

    res = await db.execute(select(Task).where(Task.id == t_uuid))
    t = res.scalar_one_or_none()
    if not t:
        raise HTTPException(status_code=404, detail="task not found")

    return t.to_dict()


@router.get("/queue/stats")
async def queue_stats(db: AsyncSession = Depends(get_db)):
    """
    Simple queue stats derived from DB counts by TaskStatus.
    (If you want Redis stream stats too, we can add them once we know redis_queue API.)
    """
    try:
        stmt = select(Task.status, func.count(Task.id)).group_by(Task.status)
        res = await db.execute(stmt)
        rows = res.all()
        counts = {}
        for row in rows:
            if row[0] is not None:
                counts[row[0].value] = row[1]
            else:
                counts["UNKNOWN"] = row[1]

        total = sum(counts.values()) if counts else 0
        return {
            "total_tasks": total,
            "counts": counts,
        }
    except Exception as e:
        print(f"❌ Error fetching queue stats: {e}")
        return {
            "total_tasks": 0,
            "counts": {},
            "error": str(e)
        }


async def _trigger_child_tasks(db: AsyncSession, parent_task_id: uuid.UUID, output_data: Dict[str, Any]):
    """
    Propagate parent task output to child tasks and enqueue them if all parents are complete.
    This is a reusable helper for triggering child tasks after a parent completes.
    """
    from orchestrator.db.models import Task, TaskDependency, TaskStatus
    
    # Find child tasks
    dep_res = await db.execute(select(TaskDependency).where(TaskDependency.parent_id == parent_task_id))
    deps = dep_res.scalars().all()
    child_ids = [d.child_id for d in deps]

    # For each child task: merge parent's output into child's input_data
    for child_id in child_ids:
        c_res = await db.execute(select(Task).where(Task.id == child_id))
        child = c_res.scalar_one_or_none()
        if not child:
            continue

        # Merge: parent_outputs dict
        merged = dict(child.input_data or {})
        parent_key = str(parent_task_id)
        merged.setdefault("parent_outputs", {})
        merged["parent_outputs"][parent_key] = output_data or {}

        # Update input_data
        await db.execute(update(Task).where(Task.id == child.id).values(input_data=merged))
        
        # Check if all parents of this child have completed
        all_parents_stmt = (
            select(Task.status)
            .join(TaskDependency, Task.id == TaskDependency.parent_id)
            .where(TaskDependency.child_id == child.id)
        )
        parent_statuses_res = await db.execute(all_parents_stmt)
        parent_statuses = [s[0] for s in parent_statuses_res.all()]

        if all(s == TaskStatus.COMPLETED for s in parent_statuses):
            # All parents complete - enqueue this child task immediately
            print(f"✅ All parents of child {str(child.id)[:8]} are complete. Enqueueing now...")
            try:
                # Get fresh child data
                c_fresh = await db.execute(select(Task).where(Task.id == child.id))
                child_task = c_fresh.scalar_one_or_none()
                if child_task and child_task.status == TaskStatus.PENDING:
                    payload = {
                        "workflow_id": str(child_task.workflow_id),
                        "task_id": str(child_task.id),
                        "task_type": child_task.task_type,
                        "input_data": child_task.input_data or {},
                        "step_number": child_task.step_number,
                        "required_capability": child_task.required_capability,
                    }
                    stream = redis_queue.get_stream_name_for_capability(child_task.required_capability)
                    await redis_queue.push_task(task_id=str(child_task.id), task_data=payload, stream_override=stream)
                    await db.execute(update(Task).where(Task.id == child_task.id).values(status=TaskStatus.QUEUED))
                    await db.commit()
                    print(f"✅ Child task {str(child_task.id)[:8]} enqueued to {stream}")
            except Exception as e:
                print(f"❌ Failed to enqueue child task: {e}")

    await db.commit()


@router.post("/tasks/{task_id}/complete")
async def complete_task(task_id: str, payload: Dict[str, Any], db: AsyncSession = Depends(get_db)):
    """
    Called when worker completes a task. Payload may contain 'result' and 'output_data'.
    Propagates to child tasks by merging output into their input_data.
    """
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid task id")

    res = await db.execute(select(Task).where(Task.id == task_uuid))
    task = res.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Update task result & status
    task.result = payload.get("result", {})
    task.output_data = payload.get("output_data", task.result)
    task.status = TaskStatus.COMPLETED if payload.get("success", True) else TaskStatus.FAILED
    task.completed_at = datetime.utcnow()
    
    # Store confidence score if provided
    confidence = payload.get("confidence", payload.get("result", {}).get("confidence"))
    if confidence is not None:
        task.result = task.result or {}
        task.result["confidence"] = confidence

    # Metrics: task completion + duration
    try:
        capability = task.required_capability or task.task_type or "default"
        worker_type = capability
        duration = 0.0
        if task.started_at and task.completed_at:
            duration = (task.completed_at - task.started_at).total_seconds()
        status_label = "completed" if task.status == TaskStatus.COMPLETED else "failed"
        track_task_completion(worker_type=worker_type, capability=capability, status=status_label, duration=duration)

        # LLM-specific metrics (tokens + generation time)
        if capability == "llm" and isinstance(task.output_data, dict):
            model = str(task.output_data.get("model") or "unknown")
            tokens = task.output_data.get("tokens") or {}
            if isinstance(tokens, dict):
                prompt_tokens = int(tokens.get("prompt") or tokens.get("prompt_tokens") or 0)
                completion_tokens = int(tokens.get("completion") or tokens.get("completion_tokens") or 0)
                if prompt_tokens or completion_tokens:
                    track_llm_tokens(model=model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)

            gen_duration = task.output_data.get("duration_seconds")
            if isinstance(gen_duration, (int, float)) and gen_duration > 0:
                track_llm_generation(model=model, duration=float(gen_duration))
            elif duration > 0:
                track_llm_generation(model=model, duration=float(duration))
    except Exception:
        pass

    await db.commit()

    # Broadcast task update via WebSocket pub/sub for real-time UI updates
    try:
        await broadcast_task_update(str(task.workflow_id), task)
    except Exception as e:
        # Don't fail the request if broadcast fails
        print(f"⚠️ Failed to broadcast task update: {e}")

    # If failed -> attempt self-correction with intelligent replanning
    if task.status == TaskStatus.FAILED:
        wf_res = await db.execute(select(Workflow).where(Workflow.id == task.workflow_id))
        wf = wf_res.scalar_one_or_none()

        if wf:
            # Read metadata and track attempts
            meta = wf.workflow_metadata or {}
            attempts = meta.get("self_correction_attempts", 0)

            if attempts < 2:  # Allow 2 recovery attempts
                print(f"🔄 Self-correction attempt {attempts + 1}/2 for failed task {str(task.id)[:8]}")
                
                # Analyze the failure
                error_msg = task.error or payload.get("error", "Unknown error")
                task_data = {
                    "task_type": task.task_type,
                    "input_data": task.input_data or {},
                    "output_data": task.output_data or {},
                }
                
                try:
                    failure_analysis = await analyze_failure(
                        task_data=task_data,
                        error=error_msg,
                        parent_outputs=task.input_data.get("parent_outputs") if task.input_data else None,
                    )
                    
                    # Create recovery plan
                    user_message = meta.get("user_message", "Complete the task")
                    recovery_plan = await create_recovery_plan(
                        user_message=user_message,
                        failed_task=task_data,
                        failure_analysis=failure_analysis,
                    )
                    
                    if recovery_plan and recovery_plan.new_steps:
                        print(f"✨ Generated recovery plan: {recovery_plan.strategy}")
                        print(f"   {len(recovery_plan.new_steps)} new steps: {recovery_plan.explanation}")
                        
                        # Update metadata
                        meta["self_correction_attempts"] = attempts + 1
                        meta["last_recovery_strategy"] = recovery_plan.strategy
                        wf.workflow_metadata = meta
                        
                        # Create recovery tasks
                        recovery_tasks = await _create_recovery_tasks(
                            db=db,
                            workflow_id=wf.id,
                            recovery_steps=recovery_plan.new_steps,
                            base_step_number=(task.step_number or 0) + 100,  # Offset to avoid conflicts
                        )
                        
                        # Enqueue recovery tasks
                        for recovery_task in recovery_tasks:
                            if recovery_task.status == TaskStatus.PENDING and not recovery_task.input_data.get("depends_on"):
                                # Only enqueue root recovery tasks (no dependencies)
                                payload_recovery = {
                                    "workflow_id": str(recovery_task.workflow_id),
                                    "task_id": str(recovery_task.id),
                                    "task_type": recovery_task.task_type,
                                    "input_data": recovery_task.input_data or {},
                                    "step_number": recovery_task.step_number,
                                    "required_capability": recovery_task.required_capability,
                                }
                                stream = redis_queue.get_stream_name_for_capability(recovery_task.required_capability)
                                await redis_queue.push_task(
                                    task_id=str(recovery_task.id),
                                    task_data=payload_recovery,
                                    stream_override=stream,
                                )
                                await db.execute(update(Task).where(Task.id == recovery_task.id).values(status=TaskStatus.QUEUED))
                        
                        # Keep workflow running
                        wf.status = WorkflowStatus.RUNNING
                        await db.commit()
                        return {
                            "status": "self_correction_recovery_plan_created",
                            "strategy": recovery_plan.strategy,
                            "recovery_tasks": len(recovery_tasks),
                        }
                
                except Exception as e:
                    print(f"⚠️ Self-correction failed: {e}")
                    # Fall through to simple LLM recovery

                # Fallback: simple LLM recovery (original behavior)
                meta["self_correction_attempts"] = attempts + 1
                wf.workflow_metadata = meta

                # Determine next step number
                step_q = (
                    select(Task.step_number)
                    .where(Task.workflow_id == wf.id)
                    .order_by(Task.step_number.desc())
                    .limit(1)
                )
                max_step_res = await db.execute(step_q)
                last_step = max_step_res.scalar_one_or_none() or 0
                next_step = last_step + 1

                # Create a recovery LLM task
                recovery_prompt = (
                    "You are the Agent Brain recovery specialist. "
                    "A previous step failed. Diagnose why, re-plan, and produce the best possible answer. "
                    "Use any available parent outputs. If tools failed, attempt alternative reasoning. "
                    "Output should be concise, actionable, and avoid repeating the same failing step."
                )

                recovery_task = Task(
                    workflow_id=wf.id,
                    task_type="llm",
                    required_capability="llm",
                    input_data={
                        "system_prompt": recovery_prompt,
                        "prompt": meta.get("user_message", "Continue the task and recover from the failure."),
                        "llm_role": "planner",
                        "role": "planner",
                        "failed_task": {
                            "task_type": task.task_type,
                            "step_number": task.step_number,
                            "input_data": task.input_data,
                            "error": task.error or payload.get("result") or payload.get("output_data"),
                            "output_data": task.output_data,
                            "parent_outputs": task.input_data.get("parent_outputs", {}) if task.input_data else {},
                        },
                    },
                    status=TaskStatus.PENDING,
                    step_number=next_step,
                )

                db.add(recovery_task)
                await db.flush()  # assign UUID

                # Enqueue recovery task immediately
                payload_recovery = {
                    "workflow_id": str(recovery_task.workflow_id),
                    "task_id": str(recovery_task.id),
                    "task_type": recovery_task.task_type,
                    "input_data": recovery_task.input_data or {},
                    "step_number": recovery_task.step_number,
                    "required_capability": recovery_task.required_capability,
                }
                stream = redis_queue.get_stream_name_for_capability(recovery_task.required_capability)
                await redis_queue.push_task(task_id=str(recovery_task.id), task_data=payload_recovery, stream_override=stream)
                await db.execute(update(Task).where(Task.id == recovery_task.id).values(status=TaskStatus.QUEUED))

                # Keep workflow running
                wf.status = WorkflowStatus.RUNNING
                await db.commit()
                return {"status": "task_failed_self_correction_enqueued", "recovery_task": str(recovery_task.id)}

            # If already attempted correction twice, fail the workflow
            wf.status = WorkflowStatus.FAILED
            await db.commit()

        return {"status": "task_failed_and_workflow_marked_failed"}
    
    # Check output quality for successful tasks
    if task.status == TaskStatus.COMPLETED and task.output_data:
        is_acceptable, quality_score, issue = evaluate_output_quality(
            task_type=task.task_type or "",
            output_data=task.output_data,
        )
        
        # Store quality metrics
        if task.result is None:
            task.result = {}
        task.result["quality_score"] = quality_score
        if issue:
            task.result["quality_issue"] = issue
        
        # If quality is too low, trigger replanning
        if not is_acceptable:
            print(f"⚠️ Task {str(task.id)[:8]} completed but quality too low ({quality_score:.2f}): {issue}")
            
            # Get workflow for replanning
            wf_res = await db.execute(select(Workflow).where(Workflow.id == task.workflow_id))
            wf = wf_res.scalar_one_or_none()
            
            if wf:
                meta = wf.workflow_metadata or {}
                quality_retries = meta.get("quality_retry_attempts", 0)
                
                if quality_retries < 1:  # One quality-based retry
                    print(f"🔄 Attempting quality improvement retry")
                    meta["quality_retry_attempts"] = quality_retries + 1
                    wf.workflow_metadata = meta
                    
                    # Create improved retry task
                    task_data = {
                        "task_type": task.task_type,
                        "input_data": task.input_data or {},
                        "output_data": task.output_data or {},
                    }
                    
                    try:
                        failure_analysis = await analyze_failure(
                            task_data=task_data,
                            error=f"Low quality output: {issue}",
                        )
                        
                        user_message = meta.get("user_message", "")
                        recovery_plan = await create_recovery_plan(
                            user_message=user_message,
                            failed_task=task_data,
                            failure_analysis=failure_analysis,
                        )
                        
                        if recovery_plan:
                            recovery_tasks = await _create_recovery_tasks(
                                db=db,
                                workflow_id=wf.id,
                                recovery_steps=recovery_plan.new_steps,
                                base_step_number=(task.step_number or 0) + 200,
                            )
                            
                            for recovery_task in recovery_tasks:
                                if recovery_task.status == TaskStatus.PENDING and not recovery_task.input_data.get("depends_on"):
                                    payload_recovery = {
                                        "workflow_id": str(recovery_task.workflow_id),
                                        "task_id": str(recovery_task.id),
                                        "task_type": recovery_task.task_type,
                                        "input_data": recovery_task.input_data or {},
                                        "step_number": recovery_task.step_number,
                                        "required_capability": recovery_task.required_capability,
                                    }
                                    stream = redis_queue.get_stream_name_for_capability(recovery_task.required_capability)
                                    await redis_queue.push_task(
                                        task_id=str(recovery_task.id),
                                        task_data=payload_recovery,
                                        stream_override=stream,
                                    )
                                    await db.execute(update(Task).where(Task.id == recovery_task.id).values(status=TaskStatus.QUEUED))
                            
                            await db.commit()
                            print(f"✨ Quality improvement plan created with {len(recovery_tasks)} tasks")
                    
                    except Exception as e:
                        print(f"⚠️ Quality improvement failed: {e}")
        
        await db.commit()

    # Trigger child tasks using the shared helper
    await _trigger_child_tasks(db, task.id, task.output_data or {})

    # After processing child tasks, check if this completed task finishes the workflow
    all_tasks_res = await db.execute(select(Task).where(Task.workflow_id == task.workflow_id))
    all_tasks = all_tasks_res.scalars().all()
    if all(t.status == TaskStatus.COMPLETED for t in all_tasks):
        wf_res = await db.execute(select(Workflow).where(Workflow.id == task.workflow_id))
        wf = wf_res.scalar_one_or_none()
        if wf:
            wf.status = WorkflowStatus.COMPLETED
            await db.commit()
            
            # Broadcast workflow completion
            try:
                from orchestrator.api.websocket_routes import manager
                redis_client = await manager.get_redis()
                channel = f"helixai:workflow:{str(wf.id)}:updates"
                message = {
                    "type": "workflow_completed",
                    "payload": {
                        "workflow_id": str(wf.id),
                        "status": "completed",
                        "completed_at": wf.completed_at.isoformat() if wf.completed_at else None
                    }
                }
                import json
                await redis_client.publish(channel, json.dumps(message))
            except Exception as e:
                print(f"⚠️ Failed to broadcast workflow completion: {e}")

            try:
                WORKFLOWS_TOTAL.labels(status="completed").inc()
                if wf.created_at and task.completed_at:
                    WORKFLOW_DURATION.observe((task.completed_at - wf.created_at).total_seconds())
            except Exception:
                pass

    return {"status": "ok", "propagated_to_children": [str(c) for c in child_ids]}

@router.post("/workflows/{workflow_id}/tasks")
async def create_task_in_workflow(
    workflow_id: str,
    req: CreateTaskRequest,
    db: AsyncSession = Depends(get_db)
):
    """Dynamically add a single task to an existing workflow."""

    # 1. Validate workflow exists
    try:
        wf_uuid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow id")

    res = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = res.scalar_one_or_none()

    if not wf:
        raise HTTPException(status_code=404, detail="workflow not found")

    # 2. Determine next step number
    step_q = (
        select(Task.step_number)
        .where(Task.workflow_id == wf_uuid)
        .order_by(Task.step_number.desc())
        .limit(1)
    )
    max_step_res = await db.execute(step_q)
    last_step = max_step_res.scalar_one_or_none() or 0
    next_step = last_step + 1

    # 3. Create task row
    new_task = Task(
        workflow_id=wf_uuid,
        task_type=req.task_type,
        required_capability=req.required_capability or req.task_type,
        input_data=req.input_data or {},
        status=TaskStatus.PENDING,
        step_number=next_step,
    )
    db.add(new_task)
    await db.flush()  # assign UUID

    # 4. Deal with dependencies
    # Format: "depends_on" can be step numbers or task IDs
    if hasattr(req, "depends_on") and req.depends_on:
        for parent_identifier in req.depends_on:

            # Case 1 — dependency is a step number
            if isinstance(parent_identifier, int):
                parent_task_id_q = select(Task.id).where(
                    Task.workflow_id == wf_uuid,
                    Task.step_number == parent_identifier
                )
                parent_task_id = (await db.execute(parent_task_id_q)).scalar_one_or_none()
                if not parent_task_id:
                    raise HTTPException(
                        400, detail=f"Parent step {parent_identifier} not found"
                    )

            # Case 2 — dependency is a task UUID
            else:
                try:
                    parent_task_id = uuid.UUID(parent_identifier)
                except Exception:
                    raise HTTPException(400, detail=f"Invalid parent id: {parent_identifier}")

            dep = TaskDependency(
                parent_id=parent_task_id,
                child_id=new_task.id
            )
            db.add(dep)

    await db.commit()
    await db.refresh(new_task)

    return {
        "workflow_id": workflow_id,
        "task_id": str(new_task.id),
        "step_number": next_step,
        "status": "PENDING",
    }
