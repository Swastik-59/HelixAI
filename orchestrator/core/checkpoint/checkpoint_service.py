"""
Checkpoint Service - Workflow State Management

Provides functionality to:
- Create checkpoints of workflow state
- Restore workflows from checkpoints
- Resume failed workflows from last known good state
- List and manage checkpoints
"""

from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import (
    Workflow, Task, TaskDependency, WorkflowStatus, TaskStatus,
    WorkflowCheckpoint, CheckpointReason
)
from orchestrator.messaging.redis_queue import redis_queue


class CheckpointService:
    """Service for managing workflow checkpoints"""
    
    @staticmethod
    async def create_checkpoint(
        workflow_id: UUID,
        reason: CheckpointReason,
        description: Optional[str] = None,
        session: Optional[AsyncSession] = None,
    ) -> Optional[WorkflowCheckpoint]:
        """
        Create a checkpoint of the current workflow state.
        
        Args:
            workflow_id: The workflow to checkpoint
            reason: Why the checkpoint is being created
            description: Optional human-readable description
            session: Optional existing session (creates new if not provided)
        
        Returns:
            The created checkpoint or None if workflow not found
        """
        should_close = session is None
        if session is None:
            session = AsyncSessionLocal()
        
        try:
            # Get workflow
            wf_result = await session.execute(
                select(Workflow).where(Workflow.id == workflow_id)
            )
            workflow = wf_result.scalar_one_or_none()
            if not workflow:
                return None
            
            # Get all tasks for this workflow
            tasks_result = await session.execute(
                select(Task).where(Task.workflow_id == workflow_id)
            )
            tasks = tasks_result.scalars().all()
            
            # Build tasks snapshot
            tasks_snapshot = []
            last_completed_step = None
            
            for task in tasks:
                task_data = {
                    "task_id": str(task.id),
                    "task_type": task.task_type,
                    "required_capability": task.required_capability,
                    "status": task.status.value,
                    "step_number": task.step_number,
                    "input_data": task.input_data,
                    "output_data": task.output_data,
                    "result": task.result,
                    "error": task.error,
                    "retry_count": task.retry_count,
                }
                tasks_snapshot.append(task_data)
                
                # Track last completed step
                if task.status == TaskStatus.COMPLETED and task.step_number:
                    if last_completed_step is None or task.step_number > last_completed_step:
                        last_completed_step = task.step_number
            
            # Create checkpoint
            checkpoint = WorkflowCheckpoint(
                workflow_id=workflow_id,
                reason=reason,
                description=description or f"Checkpoint: {reason.value}",
                workflow_status=workflow.status,
                workflow_metadata=workflow.workflow_metadata or {},
                tasks_snapshot=tasks_snapshot,
                last_completed_step=last_completed_step,
            )
            
            session.add(checkpoint)
            await session.commit()
            await session.refresh(checkpoint)
            
            print(f"📸 Checkpoint created: {checkpoint.id} for workflow {workflow_id}")
            return checkpoint
            
        except Exception as e:
            print(f"❌ Checkpoint creation failed: {e}")
            await session.rollback()
            return None
        finally:
            if should_close:
                await session.close()
    
    @staticmethod
    async def restore_from_checkpoint(
        checkpoint_id: UUID,
        reset_failed_tasks: bool = True,
        session: Optional[AsyncSession] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Restore a workflow to a checkpoint state.
        
        This will:
        - Reset failed/running tasks to PENDING
        - Optionally reset from a specific step
        - Re-enqueue tasks that need to be reprocessed
        
        Args:
            checkpoint_id: The checkpoint to restore from
            reset_failed_tasks: If True, reset FAILED tasks to PENDING
            session: Optional existing session
        
        Returns:
            Dict with restore status and details
        """
        should_close = session is None
        if session is None:
            session = AsyncSessionLocal()
        
        try:
            # Get checkpoint
            cp_result = await session.execute(
                select(WorkflowCheckpoint).where(WorkflowCheckpoint.id == checkpoint_id)
            )
            checkpoint = cp_result.scalar_one_or_none()
            if not checkpoint:
                return {"success": False, "error": "Checkpoint not found"}
            
            workflow_id = checkpoint.workflow_id
            
            # Get workflow
            wf_result = await session.execute(
                select(Workflow).where(Workflow.id == workflow_id)
            )
            workflow = wf_result.scalar_one_or_none()
            if not workflow:
                return {"success": False, "error": "Workflow not found"}
            
            # Get current tasks
            tasks_result = await session.execute(
                select(Task).where(Task.workflow_id == workflow_id)
            )
            tasks = {str(t.id): t for t in tasks_result.scalars().all()}
            
            # Build lookup from checkpoint snapshot
            checkpoint_tasks = {t["task_id"]: t for t in checkpoint.tasks_snapshot}
            
            reset_count = 0
            
            for task_id, task in tasks.items():
                cp_task = checkpoint_tasks.get(task_id)
                
                if not cp_task:
                    # Task created after checkpoint - mark as PENDING
                    task.status = TaskStatus.PENDING
                    task.output_data = None
                    task.result = None
                    task.error = None
                    reset_count += 1
                elif task.status in (TaskStatus.FAILED, TaskStatus.RUNNING):
                    if reset_failed_tasks:
                        # Reset to checkpoint state or PENDING
                        cp_status = TaskStatus(cp_task["status"])
                        if cp_status == TaskStatus.COMPLETED:
                            # Was completed at checkpoint, restore output
                            task.status = TaskStatus.COMPLETED
                            task.output_data = cp_task.get("output_data")
                            task.result = cp_task.get("result")
                        else:
                            # Reset to PENDING for re-execution
                            task.status = TaskStatus.PENDING
                            task.output_data = None
                            task.result = None
                            task.error = None
                            reset_count += 1
            
            # Reset workflow status to RUNNING
            workflow.status = WorkflowStatus.RUNNING
            
            await session.commit()
            
            print(f"🔄 Restored workflow {workflow_id} from checkpoint {checkpoint_id}")
            print(f"   Reset {reset_count} tasks to PENDING")
            
            return {
                "success": True,
                "workflow_id": str(workflow_id),
                "checkpoint_id": str(checkpoint_id),
                "tasks_reset": reset_count,
                "message": f"Restored from checkpoint. {reset_count} tasks will be re-executed."
            }
            
        except Exception as e:
            print(f"❌ Checkpoint restore failed: {e}")
            await session.rollback()
            return {"success": False, "error": str(e)}
        finally:
            if should_close:
                await session.close()
    
    @staticmethod
    async def list_checkpoints(
        workflow_id: UUID,
        limit: int = 10,
        session: Optional[AsyncSession] = None,
    ) -> List[Dict[str, Any]]:
        """
        List checkpoints for a workflow.
        
        Args:
            workflow_id: The workflow to get checkpoints for
            limit: Max number of checkpoints to return
            session: Optional existing session
        
        Returns:
            List of checkpoint dicts
        """
        should_close = session is None
        if session is None:
            session = AsyncSessionLocal()
        
        try:
            result = await session.execute(
                select(WorkflowCheckpoint)
                .where(WorkflowCheckpoint.workflow_id == workflow_id)
                .order_by(WorkflowCheckpoint.created_at.desc())
                .limit(limit)
            )
            checkpoints = result.scalars().all()
            return [cp.to_dict() for cp in checkpoints]
            
        except Exception as e:
            print(f"❌ List checkpoints failed: {e}")
            return []
        finally:
            if should_close:
                await session.close()
    
    @staticmethod
    async def delete_checkpoint(
        checkpoint_id: UUID,
        session: Optional[AsyncSession] = None,
    ) -> bool:
        """Delete a checkpoint"""
        should_close = session is None
        if session is None:
            session = AsyncSessionLocal()
        
        try:
            await session.execute(
                delete(WorkflowCheckpoint).where(WorkflowCheckpoint.id == checkpoint_id)
            )
            await session.commit()
            return True
        except Exception as e:
            print(f"❌ Delete checkpoint failed: {e}")
            await session.rollback()
            return False
        finally:
            if should_close:
                await session.close()
    
    @staticmethod
    async def cleanup_old_checkpoints(
        workflow_id: UUID,
        keep_count: int = 5,
        session: Optional[AsyncSession] = None,
    ) -> int:
        """
        Delete old checkpoints, keeping only the most recent ones.
        
        Args:
            workflow_id: The workflow to cleanup checkpoints for
            keep_count: Number of most recent checkpoints to keep
            session: Optional existing session
        
        Returns:
            Number of checkpoints deleted
        """
        should_close = session is None
        if session is None:
            session = AsyncSessionLocal()
        
        try:
            # Get all checkpoints ordered by date
            result = await session.execute(
                select(WorkflowCheckpoint)
                .where(WorkflowCheckpoint.workflow_id == workflow_id)
                .order_by(WorkflowCheckpoint.created_at.desc())
            )
            checkpoints = result.scalars().all()
            
            # Delete all but the most recent `keep_count`
            deleted = 0
            for cp in checkpoints[keep_count:]:
                await session.execute(
                    delete(WorkflowCheckpoint).where(WorkflowCheckpoint.id == cp.id)
                )
                deleted += 1
            
            await session.commit()
            return deleted
            
        except Exception as e:
            print(f"❌ Cleanup checkpoints failed: {e}")
            await session.rollback()
            return 0
        finally:
            if should_close:
                await session.close()


# Convenience functions for direct use
async def create_checkpoint(
    workflow_id: UUID,
    reason: CheckpointReason,
    description: Optional[str] = None,
) -> Optional[WorkflowCheckpoint]:
    """Convenience function to create a checkpoint"""
    return await CheckpointService.create_checkpoint(workflow_id, reason, description)


async def restore_from_checkpoint(
    checkpoint_id: UUID,
    reset_failed_tasks: bool = True,
) -> Optional[Dict[str, Any]]:
    """Convenience function to restore from a checkpoint"""
    return await CheckpointService.restore_from_checkpoint(checkpoint_id, reset_failed_tasks)


async def list_checkpoints(
    workflow_id: UUID,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Convenience function to list checkpoints"""
    return await CheckpointService.list_checkpoints(workflow_id, limit)
