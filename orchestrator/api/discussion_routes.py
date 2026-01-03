"""
Multi-Model Discussion API Routes

Endpoints for creating and streaming multi-model discussions.
"""

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
import asyncio
import json
import redis.asyncio as aioredis
import os

from orchestrator.core.multimodel_discussion import (
    get_discussion_service,
    DiscussionMode,
    Discussion,
)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

router = APIRouter(prefix="/discussions", tags=["discussions"])


# ==================== Request/Response Models ====================

class CreateDiscussionRequest(BaseModel):
    """Request to start a multi-model discussion"""
    query: str = Field(..., description="The question/topic to discuss")
    mode: str = Field(
        default="consensus",
        description="Discussion mode: debate, consensus, review, round_robin, expert_panel"
    )
    model_ids: Optional[List[str]] = Field(
        default=None, 
        description="Specific model IDs to use (None = use all available)"
    )
    max_turns: int = Field(default=3, ge=1, le=5, description="Maximum discussion rounds")
    conversation_history: Optional[List[Dict[str, str]]] = Field(
        default=None, 
        description="Previous conversation for context"
    )


class DiscussionResponse(BaseModel):
    """Response with discussion ID"""
    discussion_id: str
    status: str
    mode: str
    participating_models: List[Dict[str, str]]
    message: str


class ModelsResponse(BaseModel):
    """Available models for discussions"""
    models: List[Dict[str, str]]
    multi_model_enabled: bool


class DiscussionListResponse(BaseModel):
    """List of past discussions"""
    discussions: List[Dict[str, Any]]
    total: int


# ==================== Endpoints ====================

@router.get("/history", response_model=DiscussionListResponse)
async def list_discussions(
    limit: int = 50,
    status: Optional[str] = None,
):
    """
    List past discussions from database.
    
    Optional status filter: initializing, running, stopped, completed, failed
    """
    service = get_discussion_service()
    discussions = await service.list_discussions(limit=limit, status_filter=status)
    
    return DiscussionListResponse(
        discussions=discussions,
        total=len(discussions)
    )


@router.get("/history/{discussion_id}")
async def get_past_discussion(discussion_id: str):
    """
    Get a past discussion from database by ID.
    
    Unlike GET /{discussion_id} which only works for active discussions,
    this endpoint retrieves completed/stopped discussions from the database.
    """
    service = get_discussion_service()
    
    # First check active discussions
    discussion = service.get_discussion(discussion_id)
    if discussion:
        return discussion.to_dict()
    
    # Then check database
    db_discussion = await service.get_discussion_from_db(discussion_id)
    if db_discussion:
        return db_discussion
    
    raise HTTPException(status_code=404, detail="Discussion not found")


@router.get("/models", response_model=ModelsResponse)
async def get_available_models():
    """Get list of available models for discussions"""
    service = get_discussion_service()
    models = service.get_available_models()
    
    return ModelsResponse(
        models=models,
        multi_model_enabled=len(models) > 1
    )


@router.post("", response_model=DiscussionResponse)
async def create_discussion(request: CreateDiscussionRequest):
    """
    Start a new multi-model discussion.
    
    Returns a discussion_id that can be used to stream updates via:
    - WebSocket: ws://host/api/v1/discussions/{discussion_id}/ws
    - SSE: GET /api/v1/discussions/{discussion_id}/stream
    """
    service = get_discussion_service()
    
    # Validate mode
    try:
        mode = DiscussionMode(request.mode.lower())
    except ValueError:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid mode. Must be one of: {[m.value for m in DiscussionMode]}"
        )
    
    # Start discussion
    discussion = await service.create_discussion(
        query=request.query,
        mode=mode,
        model_ids=request.model_ids,
        max_turns=request.max_turns,
        conversation_history=request.conversation_history,
    )
    
    return DiscussionResponse(
        discussion_id=discussion.discussion_id,
        status="started",
        mode=discussion.mode.value,
        participating_models=discussion.participating_models,
        message=f"Discussion started with {len(discussion.participating_models)} models"
    )


@router.get("/{discussion_id}")
async def get_discussion(discussion_id: str):
    """Get current state of a discussion"""
    service = get_discussion_service()
    discussion = service.get_discussion(discussion_id)
    
    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")
    
    return discussion.to_dict()


@router.post("/{discussion_id}/stop")
async def stop_discussion(discussion_id: str):
    """
    Stop a discussion immediately.
    
    Stops all model generation and marks the discussion as complete.
    """
    service = get_discussion_service()
    
    stopped = await service.stop_discussion(discussion_id)
    
    if not stopped:
        raise HTTPException(status_code=404, detail="Discussion not found or already stopped")
    
    return {
        "discussion_id": discussion_id,
        "status": "stopped",
        "message": "Discussion stopped successfully"
    }


@router.get("/{discussion_id}/stream")
async def stream_discussion(discussion_id: str):
    """
    Stream discussion updates as Server-Sent Events (SSE).
    
    Event types:
    - discussion_started: Initial discussion info
    - phase_changed: Discussion phase changed
    - token: Individual token from a model
    - model_response: Complete model response
    - turn_completed: All models responded in a turn
    - synthesis_token: Token from final synthesis
    - discussion_completed: Discussion finished with final answer
    - error: Something went wrong
    """
    service = get_discussion_service()
    discussion = service.get_discussion(discussion_id)
    
    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")
    
    async def event_generator():
        """Generate SSE events from Redis pub/sub"""
        redis_client = await aioredis.from_url(REDIS_URL)
        pubsub = redis_client.pubsub()
        channel = f"discussion:{discussion_id}"
        
        await pubsub.subscribe(channel)
        
        # Send current state first
        yield f"data: {json.dumps({'type': 'initial_state', 'discussion': discussion.to_dict()})}\n\n"
        
        try:
            max_wait = 300  # 5 minutes max
            elapsed = 0
            
            while elapsed < max_wait:
                try:
                    message = await asyncio.wait_for(
                        pubsub.get_message(ignore_subscribe_messages=True),
                        timeout=1.0
                    )
                    
                    if message and message.get("type") == "message":
                        yield f"data: {message['data']}\n\n"
                        
                        # Check if discussion is complete
                        try:
                            data = json.loads(message["data"])
                            if data.get("type") == "discussion_completed":
                                break
                            if data.get("type") == "error":
                                break
                        except:
                            pass
                    
                except asyncio.TimeoutError:
                    # Send keepalive
                    yield f"data: {json.dumps({'type': 'keepalive'})}\n\n"
                    
                elapsed += 1
                
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
            await redis_client.close()
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@router.websocket("/{discussion_id}/ws")
async def discussion_websocket(websocket: WebSocket, discussion_id: str):
    """
    WebSocket endpoint for real-time discussion updates.
    
    More efficient than SSE for bidirectional communication.
    Client can send messages to control the discussion (future feature).
    """
    service = get_discussion_service()
    discussion = service.get_discussion(discussion_id)
    
    if not discussion:
        await websocket.close(code=4004)
        return
    
    await websocket.accept()
    
    # Connect to Redis for pub/sub
    redis_client = await aioredis.from_url(REDIS_URL)
    pubsub = redis_client.pubsub()
    channel = f"discussion:{discussion_id}"
    
    await pubsub.subscribe(channel)
    
    # Send initial state
    await websocket.send_json({
        "type": "initial_state",
        "discussion": discussion.to_dict()
    })
    
    try:
        # Listen for Redis messages and forward to WebSocket
        while True:
            try:
                message = await asyncio.wait_for(
                    pubsub.get_message(ignore_subscribe_messages=True),
                    timeout=1.0
                )
                
                if message and message.get("type") == "message":
                    data = json.loads(message["data"])
                    await websocket.send_json(data)
                    
                    # Check if discussion is complete
                    if data.get("type") in ["discussion_completed", "error"]:
                        break
                        
            except asyncio.TimeoutError:
                # Send keepalive ping
                try:
                    await websocket.send_json({"type": "ping"})
                except:
                    break
                    
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.close()
        await redis_client.close()


# ==================== Chat Integration ====================
# Helper to integrate discussions into the main chat flow

@router.post("/chat-discuss")
async def chat_with_discussion(request: CreateDiscussionRequest):
    """
    Create a discussion and return results formatted for chat.
    
    This is a convenience endpoint that waits for the discussion to complete
    and returns the final answer directly (synchronous style).
    
    For real-time streaming, use the /stream or /ws endpoints instead.
    """
    service = get_discussion_service()
    
    try:
        mode = DiscussionMode(request.mode.lower())
    except ValueError:
        mode = DiscussionMode.CONSENSUS
    
    # Start discussion
    discussion = await service.create_discussion(
        query=request.query,
        mode=mode,
        model_ids=request.model_ids,
        max_turns=request.max_turns,
        conversation_history=request.conversation_history,
    )
    
    # Wait for completion (with timeout)
    max_wait = 120  # 2 minutes
    for _ in range(max_wait * 10):  # Check every 100ms
        await asyncio.sleep(0.1)
        discussion = service.get_discussion(discussion.discussion_id)
        if discussion and discussion.phase.value == "complete":
            break
    
    if not discussion or not discussion.final_answer:
        raise HTTPException(status_code=500, detail="Discussion failed to complete")
    
    return {
        "chat_id": discussion.discussion_id,
        "response": discussion.final_answer,
        "discussion_mode": discussion.mode.value,
        "models_used": [m["name"] for m in discussion.participating_models],
        "turns": len(discussion.turns),
        "metadata": {
            "turns_detail": [t.to_dict() for t in discussion.turns],
        }
    }
