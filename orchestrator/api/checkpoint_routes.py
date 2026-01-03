"""
Checkpoint API Routes

Endpoints for managing workflow checkpoints - save, restore, list.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from orchestrator.db.database import get_db
from orchestrator.db.models import CheckpointReason
from orchestrator.core.checkpoint import (
    CheckpointService,
    create_checkpoint,
    restore_from_checkpoint,
    list_checkpoints,
)

router = APIRouter(prefix="/checkpoints", tags=["checkpoints"])


# ==================== Request/Response Models ====================

class CreateCheckpointRequest(BaseModel):
    """Request to create a checkpoint"""
    workflow_id: str = Field(..., description="Workflow ID to checkpoint")
    reason: str = Field(default="manual", description="Reason for checkpoint")
    description: Optional[str] = Field(default=None, description="Human-readable description")


class RestoreCheckpointRequest(BaseModel):
    """Request to restore from checkpoint"""
    reset_failed_tasks: bool = Field(default=True, description="Reset failed tasks to PENDING")


class CheckpointResponse(BaseModel):
    """Single checkpoint response"""
    id: str
    workflow_id: str
    reason: str
    description: Optional[str]
    workflow_status: str
    last_completed_step: Optional[int]
    created_at: str


# ==================== Endpoints ====================

@router.post("", response_model=Dict[str, Any])
async def create_workflow_checkpoint(
    request: CreateCheckpointRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Create a checkpoint of a workflow's current state.
    
    This saves:
    - Workflow status and metadata
    - All task states, inputs, and outputs
    - Progress information
    
    Use this before risky operations or for manual save points.
    """
    try:
        workflow_uuid = UUID(request.workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id")
    
    # Map reason string to enum
    try:
        reason = CheckpointReason(request.reason)
    except ValueError:
        reason = CheckpointReason.MANUAL
    
    checkpoint = await CheckpointService.create_checkpoint(
        workflow_id=workflow_uuid,
        reason=reason,
        description=request.description,
        session=db,
    )
    
    if not checkpoint:
        raise HTTPException(status_code=404, detail="Workflow not found")
    
    return {
        "success": True,
        "checkpoint": checkpoint.to_dict(),
        "message": "Checkpoint created successfully"
    }


@router.get("/workflow/{workflow_id}")
async def get_workflow_checkpoints(
    workflow_id: str,
    limit: int = 10,
    db: AsyncSession = Depends(get_db)
):
    """
    List all checkpoints for a workflow.
    
    Returns checkpoints ordered by creation time (newest first).
    """
    try:
        workflow_uuid = UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id")
    
    checkpoints = await CheckpointService.list_checkpoints(
        workflow_id=workflow_uuid,
        limit=limit,
        session=db,
    )
    
    return {
        "workflow_id": workflow_id,
        "checkpoints": checkpoints,
        "count": len(checkpoints)
    }


@router.get("/{checkpoint_id}")
async def get_checkpoint(
    checkpoint_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get details of a specific checkpoint"""
    try:
        checkpoint_uuid = UUID(checkpoint_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid checkpoint_id")
    
    from sqlalchemy import select
    from orchestrator.db.models import WorkflowCheckpoint
    
    result = await db.execute(
        select(WorkflowCheckpoint).where(WorkflowCheckpoint.id == checkpoint_uuid)
    )
    checkpoint = result.scalar_one_or_none()
    
    if not checkpoint:
        raise HTTPException(status_code=404, detail="Checkpoint not found")
    
    return checkpoint.to_dict()


@router.post("/{checkpoint_id}/restore")
async def restore_workflow_checkpoint(
    checkpoint_id: str,
    request: RestoreCheckpointRequest = RestoreCheckpointRequest(),
    db: AsyncSession = Depends(get_db)
):
    """
    Restore a workflow to a checkpoint state.
    
    This will:
    - Reset failed/running tasks back to PENDING
    - Restore completed task outputs from checkpoint
    - Set workflow status back to RUNNING
    - The scheduler will automatically re-queue pending tasks
    
    Use this to recover from failures or resume from a known good state.
    """
    try:
        checkpoint_uuid = UUID(checkpoint_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid checkpoint_id")
    
    result = await CheckpointService.restore_from_checkpoint(
        checkpoint_id=checkpoint_uuid,
        reset_failed_tasks=request.reset_failed_tasks,
        session=db,
    )
    
    if not result or not result.get("success"):
        error = result.get("error", "Unknown error") if result else "Restore failed"
        raise HTTPException(status_code=400, detail=error)
    
    return result


@router.delete("/{checkpoint_id}")
async def delete_checkpoint(
    checkpoint_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Delete a specific checkpoint"""
    try:
        checkpoint_uuid = UUID(checkpoint_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid checkpoint_id")
    
    success = await CheckpointService.delete_checkpoint(
        checkpoint_id=checkpoint_uuid,
        session=db,
    )
    
    if not success:
        raise HTTPException(status_code=404, detail="Checkpoint not found or delete failed")
    
    return {"success": True, "message": "Checkpoint deleted"}


@router.post("/workflow/{workflow_id}/cleanup")
async def cleanup_old_checkpoints(
    workflow_id: str,
    keep_count: int = 5,
    db: AsyncSession = Depends(get_db)
):
    """
    Delete old checkpoints, keeping only the most recent ones.
    
    Useful for cleaning up storage after long-running workflows.
    """
    try:
        workflow_uuid = UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id")
    
    deleted = await CheckpointService.cleanup_old_checkpoints(
        workflow_id=workflow_uuid,
        keep_count=keep_count,
        session=db,
    )
    
    return {
        "success": True,
        "workflow_id": workflow_id,
        "checkpoints_deleted": deleted,
        "checkpoints_kept": keep_count
    }
