"""
WebSocket routes for real-time updates
"""

import asyncio
import json
from typing import Dict, Set, Optional
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from uuid import UUID
import redis.asyncio as redis

from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import Task, Workflow
from orchestrator.monitoring.logging import get_logger
from sqlalchemy import select
from config.settings import settings

router = APIRouter()
logger = get_logger("helixai.websocket")

# Active WebSocket connections per workflow
active_connections: Dict[str, Set[WebSocket]] = {}


class ConnectionManager:
    """Manages WebSocket connections for workflow updates"""

    def __init__(self):
        self.connections: Dict[str, Set[WebSocket]] = {}
        self.redis_client: Optional[redis.Redis] = None
        self.pubsub_tasks: Dict[str, asyncio.Task] = {}

    async def get_redis(self) -> redis.Redis:
        """Get or create Redis connection"""
        if not self.redis_client:
            self.redis_client = await redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True
            )
        return self.redis_client

    async def connect(self, workflow_id: str, websocket: WebSocket):
        await websocket.accept()
        if workflow_id not in self.connections:
            self.connections[workflow_id] = set()
            # Start Redis pub/sub listener for this workflow
            await self._start_pubsub_listener(workflow_id)
        self.connections[workflow_id].add(websocket)
        logger.info("websocket_connected", workflow_id=workflow_id)

    def disconnect(self, workflow_id: str, websocket: WebSocket):
        if workflow_id in self.connections:
            self.connections[workflow_id].discard(websocket)
            if not self.connections[workflow_id]:
                del self.connections[workflow_id]
                # Stop Redis pub/sub listener
                self._stop_pubsub_listener(workflow_id)
        logger.info("websocket_disconnected", workflow_id=workflow_id)

    async def _start_pubsub_listener(self, workflow_id: str):
        """Start Redis pub/sub listener for workflow updates"""
        redis_client = await self.get_redis()
        pubsub = redis_client.pubsub()
        channel = f"helixai:workflow:{workflow_id}:updates"
        
        await pubsub.subscribe(channel)
        
        async def listen():
            try:
                async for message in pubsub.listen():
                    if message["type"] == "message":
                        try:
                            update = json.loads(message["data"])
                            await self.broadcast_to_workflow(workflow_id, update)
                        except json.JSONDecodeError:
                            logger.error("Invalid JSON in pub/sub message", workflow_id=workflow_id)
            except asyncio.CancelledError:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
            except Exception as e:
                logger.error("pubsub_listener_error", error=str(e), workflow_id=workflow_id)
        
        task = asyncio.create_task(listen())
        self.pubsub_tasks[workflow_id] = task

    def _stop_pubsub_listener(self, workflow_id: str):
        """Stop Redis pub/sub listener for workflow"""
        if workflow_id in self.pubsub_tasks:
            self.pubsub_tasks[workflow_id].cancel()
            del self.pubsub_tasks[workflow_id]

    async def broadcast_to_workflow(self, workflow_id: str, message: dict):
        if workflow_id in self.connections:
            disconnected = set()
            for websocket in self.connections[workflow_id]:
                try:
                    await websocket.send_json(message)
                except Exception:
                    disconnected.add(websocket)
            # Clean up disconnected
            for ws in disconnected:
                self.connections[workflow_id].discard(ws)


manager = ConnectionManager()


@router.websocket("/ws/workflows/{workflow_id}")
async def workflow_websocket(websocket: WebSocket, workflow_id: str):
    """
    WebSocket endpoint for real-time workflow updates.
    
    Sends:
    - Initial workflow state with all tasks
    - Task status updates every 5 seconds (polling)
    - Immediate updates via Redis pub/sub when tasks complete
    """
    await manager.connect(workflow_id, websocket)
    
    try:
        # Send initial state
        async with AsyncSessionLocal() as session:
            # Get workflow
            workflow = await session.get(Workflow, UUID(workflow_id))
            if not workflow:
                await websocket.send_json({
                    "type": "error",
                    "payload": {"message": "Workflow not found"}
                })
                return

            # Get tasks
            result = await session.execute(
                select(Task).where(Task.workflow_id == UUID(workflow_id))
            )
            tasks = result.scalars().all()

            # Send initial state
            await websocket.send_json({
                "type": "initial_state",
                "payload": {
                    "workflow": {
                        "id": str(workflow.id),
                        "name": workflow.name,
                        "status": workflow.status.value,
                        "created_at": workflow.created_at.isoformat() if workflow.created_at else None,
                        "started_at": workflow.started_at.isoformat() if workflow.started_at else None,
                        "completed_at": workflow.completed_at.isoformat() if workflow.completed_at else None,
                    },
                    "tasks": [task_to_dict(task) for task in tasks]
                }
            })

        # Poll for updates (as backup to pub/sub)
        while True:
            await asyncio.sleep(5)  # Poll every 5 seconds as backup
            
            async with AsyncSessionLocal() as session:
                # Get updated workflow
                workflow = await session.get(Workflow, UUID(workflow_id))
                if not workflow:
                    break

                # Get updated tasks
                result = await session.execute(
                    select(Task).where(Task.workflow_id == UUID(workflow_id))
                )
                tasks = result.scalars().all()

                # Send update
                await websocket.send_json({
                    "type": "state_update",
                    "payload": {
                        "workflow": {
                            "id": str(workflow.id),
                            "name": workflow.name,
                            "status": workflow.status.value,
                            "created_at": workflow.created_at.isoformat() if workflow.created_at else None,
                            "started_at": workflow.started_at.isoformat() if workflow.started_at else None,
                            "completed_at": workflow.completed_at.isoformat() if workflow.completed_at else None,
                        },
                        "tasks": [task_to_dict(task) for task in tasks]
                    }
                })

    except WebSocketDisconnect:
        manager.disconnect(workflow_id, websocket)
    except Exception as e:
        logger.error("websocket_error", error=str(e), workflow_id=workflow_id)
        manager.disconnect(workflow_id, websocket)


def task_to_dict(task: Task) -> dict:
    """Convert Task model to dictionary for JSON serialization"""
    return {
        "id": str(task.id),
        "workflow_id": str(task.workflow_id),
        "task_type": task.task_type,
        "name": task.name,
        "status": task.status.value,
        "input_data": task.input_data,
        "output_data": task.output_data,
        "result": task.result,
        "error": task.error,
        "required_capability": task.required_capability,
        "assigned_worker_id": str(task.assigned_worker_id) if task.assigned_worker_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
    }


# Utility function to broadcast updates (call from routes.py when task completes)
async def broadcast_task_update(workflow_id: str, task: Task):
    """
    Broadcast task update to all connected clients via Redis pub/sub.
    This enables immediate updates without waiting for polling interval.
    """
    message = {
        "type": "task_update",
        "payload": task_to_dict(task)
    }
    
    # Publish to Redis pub/sub channel for immediate delivery
    redis_client = await manager.get_redis()
    channel = f"helixai:workflow:{workflow_id}:updates"
    await redis_client.publish(channel, json.dumps(message))
