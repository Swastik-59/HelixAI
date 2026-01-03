"""
Chat API Routes

This is the ONLY API the frontend should use.
POST /chat - Send a message, get back a chat_id
GET /chat/{id}/stream - Stream the response with real-time token streaming

All workflow/task/DAG logic is automated internally.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime
import asyncio
import json
import uuid
import redis.asyncio as aioredis
import os

from orchestrator.db.database import get_db, AsyncSessionLocal
from orchestrator.db.models import (
    Workflow,
    Task,
    TaskDependency,
    WorkflowStatus,
    TaskStatus,
)
from orchestrator.messaging.redis_queue import redis_queue
from orchestrator.core.intent import classify_intent

# Redis URL for pub/sub streaming
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
from orchestrator.core.workflow_builder import build_workflow_from_intent

# Import Agent Brain for dynamic planning
from orchestrator.core.agent_brain import (
    should_use_agent_brain,
    create_plan,
    plan_to_workflow_steps,
)

# Import RAG context helper
try:
    from orchestrator.api.rag_routes import get_rag_context, DOCUMENTS_STORE
    RAG_AVAILABLE = True
except ImportError:
    RAG_AVAILABLE = False
    
    async def get_rag_context(query, collection="default", top_k=5):
        return ""
    
    DOCUMENTS_STORE = {}

# Import Memory service for automatic memory extraction
try:
    from orchestrator.core.memory.memory_service import memory_service, extract_memories_from_message
    MEMORY_AVAILABLE = True
except ImportError:
    MEMORY_AVAILABLE = False
    memory_service = None

# Import Discussion service for multi-model discussions
try:
    from orchestrator.core.multimodel_discussion import get_discussion_service, DiscussionMode
    DISCUSSION_AVAILABLE = True
except ImportError:
    DISCUSSION_AVAILABLE = False
    get_discussion_service = None

router = APIRouter(prefix="/chat", tags=["chat"])


# ==================== Discussion Task Handler ====================

async def _handle_discussion_task(db: AsyncSession, task: Task, workflow_id: uuid.UUID):
    """
    Handle a discussion task by running the multi-model discussion service.
    Updates the task with the discussion result when complete.
    """
    if not DISCUSSION_AVAILABLE:
        # Fallback: mark as failed if discussion service not available
        await db.execute(
            update(Task).where(Task.id == task.id).values(
                status=TaskStatus.FAILED,
                error="Discussion service not available",
                completed_at=datetime.utcnow()
            )
        )
        await db.commit()
        return
    
    try:
        service = get_discussion_service()
        input_data = task.input_data or {}
        
        # Parse mode
        mode_str = input_data.get("mode", "consensus")
        try:
            mode = DiscussionMode(mode_str)
        except ValueError:
            mode = DiscussionMode.CONSENSUS
        
        # Start discussion and wait for completion
        discussion = await service.create_discussion(
            query=input_data.get("query", ""),
            mode=mode,
            max_turns=input_data.get("max_turns", 3),
            conversation_history=input_data.get("conversation_history"),
        )
        
        # Wait for discussion to complete (with timeout)
        max_wait = 120  # 2 minutes
        for _ in range(max_wait * 10):
            await asyncio.sleep(0.1)
            current = service.get_discussion(discussion.discussion_id)
            if current and current.phase.value == "complete":
                break
        
        # Get final discussion state
        final_discussion = service.get_discussion(discussion.discussion_id)
        
        if final_discussion and final_discussion.final_answer:
            # Success - update task with discussion results
            output_data = {
                "discussion_id": final_discussion.discussion_id,
                "final_answer": final_discussion.final_answer,
                "turns": [t.to_dict() for t in final_discussion.turns],
                "participating_models": final_discussion.participating_models,
                "mode": final_discussion.mode.value,
            }
            
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(Task).where(Task.id == task.id).values(
                        status=TaskStatus.COMPLETED,
                        output_data=output_data,
                        completed_at=datetime.utcnow()
                    )
                )
                await session.commit()
                
                # Trigger child tasks
                from orchestrator.api.routes import _trigger_child_tasks
                await _trigger_child_tasks(session, task.id, output_data)
        else:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(Task).where(Task.id == task.id).values(
                        status=TaskStatus.FAILED,
                        error="Discussion failed to complete",
                        completed_at=datetime.utcnow()
                    )
                )
                await session.commit()
                
    except Exception as e:
        print(f"❌ Discussion task error: {e}")
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(Task).where(Task.id == task.id).values(
                    status=TaskStatus.FAILED,
                    error=str(e),
                    completed_at=datetime.utcnow()
                )
            )
            await session.commit()


# ==================== Request/Response Models ====================

class ChatMessage(BaseModel):
    """A single message in conversation history"""
    role: str  # "user" or "assistant"
    content: str


class ChatRequest(BaseModel):
    """User sends a chat message"""
    message: str = Field(..., description="The user's message")
    attachments: Optional[List[Dict[str, Any]]] = Field(default=None, description="Uploaded files")
    conversation_history: Optional[List[ChatMessage]] = Field(default=None, description="Previous messages")


class ChatResponse(BaseModel):
    """Response with chat ID to stream results"""
    chat_id: str
    status: str
    message: str


# ==================== Chat Endpoints ====================

@router.post("", response_model=ChatResponse)
async def create_chat(request: ChatRequest, db: AsyncSession = Depends(get_db)):
    """
    Send a message and get a chat_id.
    
    The backend automatically:
    1. Classifies the user's intent
    2. Checks for RAG context if documents are available
    3. Retrieves relevant memories for context
    4. Builds an appropriate workflow DAG
    5. Creates and queues all necessary tasks
    6. Returns a chat_id to stream the result
    
    The frontend ONLY needs to call this endpoint and then stream.
    """
    # Ensure Redis is connected before we try to push tasks
    if redis_queue.redis_client is None:
        await redis_queue.connect()
    
    try:
        # Check if we have documents in RAG - if so, include context
        has_rag_documents = len(DOCUMENTS_STORE) > 0
        rag_context = ""
        
        if has_rag_documents:
            # Get relevant context from uploaded documents
            rag_context = await get_rag_context(
                query=request.message,
                collection="default",
                top_k=5
            )
        
        # Get memory context for this message
        memory_context = ""
        if MEMORY_AVAILABLE and memory_service:
            try:
                # Build conversation for memory search
                conv_for_memory = []
                if request.conversation_history:
                    conv_for_memory = [{"role": m.role, "content": m.content} for m in request.conversation_history[-3:]]
                conv_for_memory.append({"role": "user", "content": request.message})
                
                memory_context = await memory_service.get_relevant_context(conv_for_memory, limit=3)
                if memory_context:
                    print(f"💾 Memory context found: {memory_context[:100]}...")
            except Exception as e:
                print(f"⚠️ Memory retrieval failed: {e}")
        
        # Auto-summarize long conversations
        if request.conversation_history and len(request.conversation_history) >= 20:
            conv_for_summary = [{"role": m.role, "content": m.content} for m in request.conversation_history]
            asyncio.create_task(_auto_summarize_if_needed(
                chat_id=str(uuid.uuid4()),
                conversation_history=conv_for_summary
            ))
        
        # Extract previous tool results from conversation for context
        previous_tool_results = []
        if request.conversation_history:
            for msg in request.conversation_history:
                # Look for tool results embedded in assistant messages
                content = msg.content if hasattr(msg, 'content') else msg.get('content', '')
                if 'search results' in content.lower() or 'scraped' in content.lower():
                    previous_tool_results.append({
                        'tool': 'web_search',
                        'output': content[:300]
                    })
        
        # Debug: Log attachments received
        if request.attachments:
            print(f"📎 Attachments received: {len(request.attachments)}")
            for att in request.attachments:
                print(f"   - {att}")
        
        # 1. Classify intent
        intent = classify_intent(
            message=request.message,
            has_attachments=bool(request.attachments) or has_rag_documents,
            conversation_history=[m.model_dump() for m in request.conversation_history] if request.conversation_history else None,
            attachments=request.attachments,
        )
        
        print(f"📋 Classified intent: {intent.intent_type.value} (confidence: {intent.confidence})")
        
        # 2. For complex requests, use Agent Brain for dynamic planning
        # BUT skip Agent Brain if this is a vision analysis request
        use_agent_brain = should_use_agent_brain(request.message)
        
        # Force skip Agent Brain for vision tasks - they should go directly to vision worker
        if intent.intent_type.value == "vision_analyze":
            use_agent_brain = False
            print(f"🖼️ Vision task detected - bypassing Agent Brain")
        
        agent_plan = None
        
        if use_agent_brain:
            print(f"🧠 Agent Brain: Analyzing request for dynamic planning...")
            agent_plan = await create_plan(
                user_message=request.message,
                conversation_history=[m.model_dump() for m in request.conversation_history] if request.conversation_history else None,
                has_documents=has_rag_documents,
                previous_tool_results=previous_tool_results if previous_tool_results else None,
            )
            if agent_plan:
                print(f"🧠 Agent Brain: Created plan with {len(agent_plan.steps)} steps")
                print(f"   Reasoning: {agent_plan.reasoning[:100]}...")
        
        # Combine RAG context and memory context
        combined_context = ""
        if rag_context:
            combined_context += rag_context
        if memory_context:
            if combined_context:
                combined_context += "\n\n"
            combined_context += memory_context
        
        # 3. Build workflow - use Agent Brain plan if available, else static builder
        if agent_plan:
            # Convert Agent Brain plan to workflow steps
            workflow_steps = plan_to_workflow_steps(agent_plan, request.message)
            workflow_spec_name = f"Agent Plan: {request.message[:40]}..."
            workflow_spec_metadata = {
                "intent": "agent_brain",
                "user_message": request.message,
                "agent_reasoning": agent_plan.reasoning,
                "has_rag_context": bool(rag_context),
                "has_memory_context": bool(memory_context),
            }
            workflow_spec_steps = workflow_steps
            
            # Inject memory context into the first LLM step if available
            if memory_context and workflow_spec_steps:
                for step in workflow_spec_steps:
                    if step.get("task_type") == "llm":
                        existing_system = step.get("input_data", {}).get("system_prompt", "")
                        step["input_data"]["system_prompt"] = f"{existing_system}\n\n{memory_context}" if existing_system else memory_context
                        break
        else:
            # Fall back to static workflow builder
            workflow_spec = build_workflow_from_intent(
                intent=intent,
                user_message=request.message,
                attachments=request.attachments,
                conversation_history=[m.model_dump() for m in request.conversation_history] if request.conversation_history else None,
                rag_context=combined_context if combined_context else None,
            )
            workflow_spec_name = workflow_spec.name
            workflow_spec_metadata = workflow_spec.metadata
            workflow_spec_steps = workflow_spec.steps
        
        # 4. Create workflow in database
        wf = Workflow(
            name=workflow_spec_name,
            status=WorkflowStatus.PENDING,
            workflow_metadata={
                **workflow_spec_metadata,
                "intent_type": intent.intent_type.value,
                "confidence": intent.confidence,
                "used_agent_brain": agent_plan is not None,
            }
        )
        db.add(wf)
        await db.commit()
        await db.refresh(wf)
        
        wf_id = wf.id
        
        # 5. Create all tasks
        # Tool names that should route to "tool" capability
        TOOL_NAMES = {"web_search", "web_scraper", "calculator", "code_executor", "file_reader", "file_writer", "file_editor", "shell_command", "extract_training_data"}
        
        id_to_task_uuid = {}
        for step in workflow_spec_steps:
            # Normalize capability - tool names should route to "tool" worker
            capability = step.get("required_capability") or step.get("task_type")
            if capability in TOOL_NAMES:
                capability = "tool"
            
            task = Task(
                workflow_id=wf_id,
                task_type=step.get("task_type"),
                required_capability=capability,
                input_data=step.get("input_data", {}),
                status=TaskStatus.PENDING,
                step_number=step.get("id"),
            )
            db.add(task)
            await db.flush()
            id_to_task_uuid[step["id"]] = task.id
        
        await db.commit()
        
        # 6. Create dependencies
        for step in workflow_spec_steps:
            child_uuid = id_to_task_uuid[step["id"]]
            for parent_id in step.get("depends_on", []):
                parent_uuid = id_to_task_uuid[parent_id]
                dep = TaskDependency(parent_id=parent_uuid, child_id=child_uuid)
                db.add(dep)
        
        await db.commit()
        
        # 7. Start the workflow - enqueue root tasks
        await db.execute(
            update(Workflow).where(Workflow.id == wf_id).values(status=WorkflowStatus.RUNNING)
        )
        await db.commit()
        
        # Enqueue tasks with no dependencies
        for step in workflow_spec_steps:
            if not step.get("depends_on"):
                task_uuid = id_to_task_uuid[step["id"]]
                task_res = await db.execute(select(Task).where(Task.id == task_uuid))
                task = task_res.scalar_one()
                
                # Handle discussion tasks specially - they run synchronously via the discussion service
                if task.required_capability == "discussion":
                    asyncio.create_task(_handle_discussion_task(db, task, wf_id))
                    await db.execute(update(Task).where(Task.id == task.id).values(status=TaskStatus.RUNNING))
                    await db.commit()
                    continue
                
                payload = {
                    "workflow_id": str(wf_id),
                    "task_id": str(task.id),
                    "task_type": task.task_type,
                    "input_data": task.input_data or {},
                    "step_number": task.step_number,
                    "required_capability": task.required_capability,
                }
                
                stream = redis_queue.get_stream_name_for_capability(task.required_capability)
                await redis_queue.push_task(task_id=str(task.id), task_data=payload, stream_override=stream)
                await db.execute(update(Task).where(Task.id == task.id).values(status=TaskStatus.QUEUED))
        
        await db.commit()
        
        return ChatResponse(
            chat_id=str(wf_id),
            status="processing",
            message="Your request is being processed",
        )
        
    except Exception as e:
        print(f"❌ Chat error: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ==================== Chat Session Endpoints ====================
# These store full conversation threads (like ChatGPT)
# IMPORTANT: These routes MUST come BEFORE the /{chat_id} routes to avoid path conflicts

from orchestrator.db.models import ChatSession


class SaveSessionRequest(BaseModel):
    """Request to save a chat session"""
    session_id: Optional[str] = None  # If provided, updates existing session
    title: str
    messages: List[Dict[str, Any]]  # Array of message objects


class SessionResponse(BaseModel):
    """Chat session response"""
    id: str
    title: str
    messages: List[Dict[str, Any]]
    message_count: int
    created_at: str
    updated_at: str


@router.post("/sessions")
async def save_chat_session(request: SaveSessionRequest, db: AsyncSession = Depends(get_db)):
    """Save or update a chat session"""
    
    if request.session_id:
        # Update existing session
        try:
            session_uuid = uuid.UUID(request.session_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid session_id")
        
        result = await db.execute(select(ChatSession).where(ChatSession.id == session_uuid))
        session = result.scalar_one_or_none()
        
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        
        session.title = request.title
        session.messages = request.messages
        session.message_count = len(request.messages)
        session.last_message_preview = request.messages[-1]["content"][:100] if request.messages else None
        
    else:
        # Create new session
        session = ChatSession(
            title=request.title,
            messages=request.messages,
            message_count=len(request.messages),
            last_message_preview=request.messages[-1]["content"][:100] if request.messages else None,
        )
        db.add(session)
    
    await db.commit()
    await db.refresh(session)
    
    return session.to_dict()


@router.get("/sessions")
async def list_chat_sessions(limit: int = 50, db: AsyncSession = Depends(get_db)):
    """List all saved chat sessions"""
    result = await db.execute(
        select(ChatSession)
        .order_by(ChatSession.updated_at.desc())
        .limit(limit)
    )
    sessions = result.scalars().all()
    
    return {
        "sessions": [s.to_dict() for s in sessions]
    }


@router.get("/sessions/{session_id}")
async def get_chat_session(session_id: str, db: AsyncSession = Depends(get_db)):
    """Get a specific chat session"""
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session_id")
    
    result = await db.execute(select(ChatSession).where(ChatSession.id == session_uuid))
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    return session.to_dict()


@router.delete("/sessions/{session_id}")
async def delete_chat_session(session_id: str, db: AsyncSession = Depends(get_db)):
    """Delete a chat session"""
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session_id")
    
    result = await db.execute(select(ChatSession).where(ChatSession.id == session_uuid))
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    await db.delete(session)
    await db.commit()
    
    return {"status": "deleted", "session_id": session_id}


# ==================== Feedback Endpoints ====================

class FeedbackRequest(BaseModel):
    """Request to submit feedback on a response"""
    message_id: str
    feedback_type: str  # "thumbs_up" or "thumbs_down"
    session_id: Optional[str] = None
    comment: Optional[str] = None
    user_message: Optional[str] = None
    assistant_response: Optional[str] = None
    tools_used: Optional[List[str]] = None


@router.post("/feedback")
async def submit_feedback(request: FeedbackRequest, db: AsyncSession = Depends(get_db)):
    """Submit thumbs up/down feedback on a response"""
    from orchestrator.db.models import Feedback, FeedbackType
    
    # Validate feedback type
    try:
        fb_type = FeedbackType(request.feedback_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid feedback_type. Use 'thumbs_up' or 'thumbs_down'")
    
    # Parse session_id if provided
    session_uuid = None
    if request.session_id:
        try:
            session_uuid = uuid.UUID(request.session_id)
        except ValueError:
            pass  # Ignore invalid UUID
    
    # Create feedback record
    feedback = Feedback(
        message_id=request.message_id,
        session_id=session_uuid,
        feedback_type=fb_type,
        comment=request.comment,
        user_message=request.user_message,
        assistant_response=request.assistant_response[:1000] if request.assistant_response else None,  # Truncate
        tools_used=request.tools_used or [],
    )
    
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    
    print(f"{'👍' if fb_type == FeedbackType.THUMBS_UP else '👎'} Feedback received for message {request.message_id}")
    
    return {
        "status": "recorded",
        "feedback_id": str(feedback.id),
        "feedback_type": fb_type.value,
    }


@router.get("/feedback/stats")
async def get_feedback_stats(db: AsyncSession = Depends(get_db)):
    """Get feedback statistics"""
    from orchestrator.db.models import Feedback, FeedbackType
    from sqlalchemy import func
    
    # Count by type
    result = await db.execute(
        select(Feedback.feedback_type, func.count(Feedback.id))
        .group_by(Feedback.feedback_type)
    )
    counts = {row[0].value: row[1] for row in result.all()}
    
    thumbs_up = counts.get("thumbs_up", 0)
    thumbs_down = counts.get("thumbs_down", 0)
    total = thumbs_up + thumbs_down
    
    return {
        "thumbs_up": thumbs_up,
        "thumbs_down": thumbs_down,
        "total": total,
        "satisfaction_rate": round(thumbs_up / total * 100, 1) if total > 0 else None,
    }


# ==================== Workflow Status Endpoints ====================
# These are for checking status of individual workflow requests

@router.get("/{chat_id}")
async def get_chat_status(chat_id: str, db: AsyncSession = Depends(get_db)):
    """Get the current status of a chat/workflow"""
    try:
        wf_uuid = uuid.UUID(chat_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid chat_id")
    
    result = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    wf = result.scalar_one_or_none()
    
    if not wf:
        raise HTTPException(status_code=404, detail="Chat not found")
    
    # Get tasks
    tasks_result = await db.execute(
        select(Task).where(Task.workflow_id == wf_uuid).order_by(Task.step_number)
    )
    tasks = tasks_result.scalars().all()
    
    # Find the final response (last completed LLM task)
    final_response = None
    for task in reversed(tasks):
        if task.status == TaskStatus.COMPLETED and task.task_type == "llm":
            output = task.output_data or task.result or {}
            # Check multiple possible keys for the response text
            final_response = (
                output.get("text") or 
                output.get("response") or 
                output.get("content") or 
                output.get("output_data", {}).get("text") or
                None
            )
            if final_response:
                break
    
    # Find downloadable content from tool tasks
    downloads = []
    for task in tasks:
        if task.status == TaskStatus.COMPLETED and task.task_type == "tool":
            output = task.output_data or task.result or {}
            if "output_data" in output:
                output = output["output_data"]
            if output.get("downloadable"):
                downloads.append({
                    "filename": output.get("suggested_filename", "download.txt"),
                    "content": output.get("full_content", ""),
                    "preview": output.get("content", "")[:500]
                })
    
    return {
        "chat_id": chat_id,
        "status": wf.status.value,
        "response": final_response,
        "downloads": downloads,
        "tasks_completed": sum(1 for t in tasks if t.status == TaskStatus.COMPLETED),
        "tasks_total": len(tasks),
    }


@router.get("/{chat_id}/stream")
async def stream_chat_response(chat_id: str, db: AsyncSession = Depends(get_db)):
    """
    Stream the chat response as Server-Sent Events (SSE).
    
    Supports real-time token-by-token streaming from LLM workers via Redis pub/sub.
    Falls back to polling if streaming not available.
    """
    try:
        wf_uuid = uuid.UUID(chat_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid chat_id")
    
    async def event_generator():
        """Generate SSE events with real-time token streaming"""
        max_wait = 600  # Max 10 minutes for complex workflows
        token_poll_interval = 0.02  # 20ms - fast token polling
        db_poll_interval = 1.0  # 1 second - slower DB polling
        elapsed = 0
        last_db_check = 0
        last_status = None
        sent_content = ""
        sent_downloads = set()
        streaming_started = False
        stream_done = False
        
        # Connect to Redis for pub/sub streaming
        redis_client = None
        pubsub = None
        stream_channel = f"llm_stream:{chat_id}"
        
        try:
            redis_client = await aioredis.from_url(REDIS_URL)
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(stream_channel)
            print(f"🌊 Subscribed to streaming channel: {stream_channel}")
        except Exception as e:
            print(f"⚠️ Redis pub/sub not available, falling back to polling: {e}")
            import traceback
            traceback.print_exc()
        
        try:
            while elapsed < max_wait:
                # Drain all available tokens from pub/sub (fast loop)
                if pubsub:
                    tokens_received = 0
                    while True:
                        try:
                            message = await asyncio.wait_for(
                                pubsub.get_message(ignore_subscribe_messages=True),
                                timeout=0.01  # 10ms timeout per token check
                            )
                            if message and message.get("type") == "message":
                                data = json.loads(message["data"])
                                
                                if data.get("type") == "start":
                                    # Model info at stream start
                                    streaming_started = True
                                    model = data.get("model", "unknown")
                                    provider = data.get("provider", "unknown")
                                    yield f"data: {json.dumps({'type': 'model_info', 'model': model, 'provider': provider})}\n\n"
                                    continue
                                
                                if data.get("type") == "token":
                                    streaming_started = True
                                    token = data.get("token", "")
                                    model = data.get("model")  # Include model if available
                                    sent_content += token
                                    event_data = {'type': 'token', 'token': token}
                                    if model:
                                        event_data['model'] = model
                                    yield f"data: {json.dumps(event_data)}\n\n"
                                    tokens_received += 1
                                    continue  # Keep draining tokens
                                
                                elif data.get("type") == "done":
                                    stream_done = True
                                    model = data.get("model")
                                    provider = data.get("provider")
                                    event_data = {'type': 'stream_done'}
                                    if model:
                                        event_data['model'] = model
                                        event_data['provider'] = provider
                                    yield f"data: {json.dumps(event_data)}\n\n"
                                    print(f"🌊 Streaming done signal received (model: {model})")
                                    break
                                
                                elif data.get("type") == "error":
                                    yield f"data: {json.dumps({'type': 'error', 'content': data.get('error', 'Streaming error')})}\n\n"
                                    break
                            else:
                                break  # No more messages
                        except asyncio.TimeoutError:
                            break  # No more tokens available
                        except Exception as e:
                            print(f"⚠️ Streaming error: {e}")
                            break
                
                # Only poll database periodically (not on every loop iteration)
                time_since_db_check = elapsed - last_db_check
                should_check_db = time_since_db_check >= db_poll_interval or stream_done or not streaming_started
                
                if should_check_db:
                    last_db_check = elapsed
                    async with AsyncSessionLocal() as session:
                        # Get workflow status
                        wf_result = await session.execute(select(Workflow).where(Workflow.id == wf_uuid))
                        wf = wf_result.scalar_one_or_none()
                        
                        if not wf:
                            yield f"data: {json.dumps({'type': 'error', 'content': 'Chat not found'})}\n\n"
                            return
                        
                        # Get tasks
                        tasks_result = await session.execute(
                            select(Task).where(Task.workflow_id == wf_uuid).order_by(Task.step_number)
                        )
                        tasks = tasks_result.scalars().all()
                        
                        # Send progress updates with reasoning steps
                        completed = sum(1 for t in tasks if t.status == TaskStatus.COMPLETED)
                        running = sum(1 for t in tasks if t.status == TaskStatus.RUNNING)
                        total = len(tasks)
                        
                        # Build reasoning steps for UI
                        steps = []
                        for task in tasks:
                            step_info = {
                                "id": str(task.id),
                                "type": task.task_type,
                                "status": task.status.value,
                                "label": _get_step_label(task),
                            }
                            if task.status == TaskStatus.COMPLETED and task.output_data:
                                # Add summary for completed steps
                                step_info["summary"] = _get_step_summary(task)
                                # Add model info if available (for LLM tasks)
                                output = task.output_data or {}
                                if "output_data" in output:
                                    output = output["output_data"]
                                if output.get("model"):
                                    step_info["model"] = output.get("model")
                                    step_info["provider"] = output.get("provider")
                            steps.append(step_info)
                        
                        status_key = f"{completed}/{total}-{running}"
                        if last_status != status_key:
                            last_status = status_key
                            yield f"data: {json.dumps({'type': 'progress', 'completed': completed, 'total': total, 'running': running, 'steps': steps})}\n\n"
                        
                        # Check for downloadable content from tool tasks
                        for task in tasks:
                            if task.status == TaskStatus.COMPLETED and task.task_type == "tool":
                                output = task.output_data or task.result or {}
                                if "output_data" in output:
                                    output = output["output_data"]
                                
                                if output.get("downloadable") and str(task.id) not in sent_downloads:
                                    sent_downloads.add(str(task.id))
                                    download_data = {
                                        'type': 'download', 
                                        'filename': output.get('suggested_filename', 'download.txt'), 
                                        'content': output.get('full_content', ''), 
                                        'preview': output.get('content', '')[:500]
                                    }
                                    print(f"📥 Sending download event: {output.get('suggested_filename')}")
                                    yield f"data: {json.dumps(download_data)}\n\n"
                        
                        # If NOT streaming, check for completed LLM response (fallback)
                        if not streaming_started:
                            for task in reversed(tasks):
                                if task.status == TaskStatus.COMPLETED and task.task_type == "llm":
                                    output = task.output_data or task.result or {}
                                    response = output.get("text") or output.get("response") or output.get("content") or output.get("output_data", {}).get("text")
                                    
                                    if response and response != sent_content:
                                        # Send new content (non-streaming fallback)
                                        new_content = response[len(sent_content):]
                                        sent_content = response
                                        yield f"data: {json.dumps({'type': 'content', 'content': new_content})}\n\n"
                        
                        # Check if workflow is done
                        if wf.status == WorkflowStatus.COMPLETED:
                            # Extract memories from this conversation (background task)
                            if MEMORY_AVAILABLE and sent_content:
                                try:
                                    # Get the user message from workflow metadata
                                    user_msg = (wf.workflow_metadata or {}).get("user_message", "")
                                    if user_msg:
                                        asyncio.create_task(
                                            _extract_memories_background(user_msg, sent_content, str(wf.id))
                                        )
                                except Exception as e:
                                    print(f"⚠️ Memory extraction skipped: {e}")
                            
                            yield f"data: {json.dumps({'type': 'done', 'status': 'completed'})}\n\n"
                            return
                        
                        if wf.status == WorkflowStatus.FAILED:
                            error_msg = "Something went wrong"
                            for task in tasks:
                                if task.status == TaskStatus.FAILED and task.error:
                                    # Transform technical errors into user-friendly messages
                                    error_msg = _get_friendly_error_message(task.error, task.task_type)
                                    break
                            yield f"data: {json.dumps({'type': 'error', 'content': error_msg})}\n\n"
                            return
                
                # Fast loop when streaming, slower when waiting
                sleep_time = token_poll_interval if streaming_started else db_poll_interval
                await asyncio.sleep(sleep_time)
                elapsed += sleep_time
            
            # Timeout
            error_msg = f"Request timed out after {int(max_wait/60)} minutes. This usually means workers are not running. Please check that all workers are started (dummy, llm, tool, rag workers)."
            yield f"data: {json.dumps({'type': 'error', 'content': error_msg})}\n\n"
        
        finally:
            # Cleanup Redis connection
            if pubsub:
                await pubsub.unsubscribe(stream_channel)
                await pubsub.close()
            if redis_client:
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


# ==================== Memory Extraction Helper ====================

async def _extract_memories_background(user_message: str, assistant_response: str, chat_id: str):
    """Background task to extract memories from a conversation"""
    if not MEMORY_AVAILABLE:
        return
    
    try:
        memories = await extract_memories_from_message(
            user_message=user_message,
            assistant_response=assistant_response,
            chat_id=chat_id
        )
        if memories:
            print(f"🧠 Extracted {len(memories)} memories from chat {chat_id[:8]}...")
    except Exception as e:
        print(f"⚠️ Memory extraction failed: {e}")


async def _auto_summarize_if_needed(chat_id: str, conversation_history: List[Dict[str, Any]]):
    """Auto-summarize conversation if it's getting too long"""
    if not MEMORY_AVAILABLE:
        return
    
    try:
        from orchestrator.core.memory.memory_service import auto_summarize_conversation
        
        # Trigger summarization every 20 messages
        if len(conversation_history) >= 20 and len(conversation_history) % 20 == 0:
            summary = await auto_summarize_conversation(
                user_id="default",  # Or extract from session
                conversation_id=chat_id,
                messages=conversation_history
            )
            if summary:
                print(f"📝 Auto-summarized conversation {chat_id[:8]}: {summary.content[:50]}...")
    except Exception as e:
        print(f"⚠️ Auto-summarization failed: {e}")


# ==================== Helper Functions for Reasoning Steps ====================

# Import specialist info for labels
from orchestrator.core.specialist_agents import get_specialist

def _get_step_label(task: Task) -> str:
    """Get a human-readable label for a task step"""
    task_type = task.task_type or "unknown"
    input_data = task.input_data or {}
    
    labels = {
        "llm": "Thinking...",
        "tool": _get_tool_label(input_data),
        "rag": "Searching knowledge base",
        "dummy": "Processing",
    }

    # Flag recovery tasks in UI
    if task_type == "llm" and input_data.get("failed_task"):
        return "🔄 Recovery / Re-plan"
    
    # Show specialist agent handling
    specialist_id = input_data.get("specialist")
    if specialist_id:
        specialist = get_specialist(specialist_id)
        if specialist:
            desc = input_data.get("description", "Processing")[:30]
            return f"{specialist.emoji} {specialist.name}: {desc}..."
    
    # Flag Agent Brain synthesis steps
    if task_type == "llm" and input_data.get("is_final_synthesis"):
        return "🧠 Synthesizing answer"
    
    # Show Agent Brain planned tool descriptions
    if input_data.get("description"):
        return f"🧠 {input_data['description'][:40]}..."
    
    return labels.get(task_type, f"Running {task_type}")


def _get_tool_label(input_data: dict) -> str:
    """Get a human-readable label for a tool task"""
    # Check both 'tool' and 'tool_name' keys for compatibility
    tool_name = input_data.get("tool") or input_data.get("tool_name", "")
    
    tool_labels = {
        "web_search": "Searching the web + Reddit",
        "calculator": "Calculating",
        "web_scraper": "Fetching web page",
        "code_executor": "Running code",
        "file_reader": "Reading file",
        "extract_training_data": "Extracting training data",
    }
    
    return tool_labels.get(tool_name, f"Using {tool_name}" if tool_name else "Using tool")


def _get_step_summary(task: Task) -> str:
    """Get a brief summary of a completed task"""
    output = task.output_data or {}
    task_type = task.task_type or "unknown"
    
    # Handle nested output_data structure
    if "output_data" in output:
        output = output["output_data"]
    
    if task_type == "tool":
        tool_name = (task.input_data or {}).get("tool") or (task.input_data or {}).get("tool_name", "")
        if tool_name == "web_search":
            # Summarize search results with Reddit count
            results = output.get("results", [])
            reddit = output.get("reddit_discussions", [])
            if results or reddit:
                return f"Found {len(results)} results + {len(reddit)} Reddit discussions"
            return "No results found"
        elif tool_name == "web_scraper":
            content_len = len(output.get("content", ""))
            return f"Fetched {content_len} characters"
        elif tool_name == "code_executor":
            success = output.get("success", False)
            return "Executed successfully" if success else "Execution failed"
        elif tool_name == "file_reader":
            return "File read successfully"
        elif tool_name == "extract_training_data":
            stats = output.get("stats", {})
            return f"Extracted {stats.get('total_examples', 0)} examples"
    elif task_type == "rag":
        chunks = output.get("chunks", output.get("documents", []))
        return f"Found {len(chunks)} relevant sections"
    elif task_type == "llm":
        if output.get("failed_task"):
            return "Recovery attempt"
        return "Response generated"
    
    return "Done"


def _get_friendly_error_message(error: str, task_type: str = None) -> str:
    """Convert technical error messages into user-friendly text"""
    error_lower = error.lower()
    
    # Connection errors
    if "connection" in error_lower or "refused" in error_lower or "timeout" in error_lower:
        if task_type == "llm":
            return "I couldn't connect to the AI model. Please make sure Ollama is running."
        elif task_type == "tool":
            return "I couldn't reach an external service. Please check your internet connection."
        return "Connection error. Please check your network and try again."
    
    # LLM specific errors
    if "model not found" in error_lower or "no model" in error_lower:
        return "The AI model isn't available. Please run 'ollama pull llama3' to download it."
    
    if "ollama" in error_lower:
        return "The AI service (Ollama) isn't responding. Please make sure it's running."
    
    # Search errors
    if "search" in error_lower and ("failed" in error_lower or "error" in error_lower):
        return "Web search failed. Please try again or rephrase your question."
    
    # Rate limiting
    if "rate limit" in error_lower or "too many requests" in error_lower:
        return "Too many requests. Please wait a moment and try again."
    
    # Memory/resource errors
    if "out of memory" in error_lower or "oom" in error_lower:
        return "The AI ran out of memory. Try a shorter question or restart the application."
    
    # Code execution errors
    if task_type == "tool" and ("execution" in error_lower or "code" in error_lower):
        return f"Code execution error: {error[:100]}" if len(error) > 100 else f"Code execution error: {error}"
    
    # Generic fallback - truncate long errors
    if len(error) > 150:
        return f"An error occurred: {error[:150]}..."
    
    return f"An error occurred: {error}"


# ==================== List Chats Endpoint ====================

@router.get("")
async def list_chats(limit: int = 20, db: AsyncSession = Depends(get_db)):
    """List recent chat sessions"""
    result = await db.execute(
        select(Workflow)
        .order_by(Workflow.created_at.desc())
        .limit(limit)
    )
    workflows = result.scalars().all()
    
    chats = []
    for wf in workflows:
        metadata = wf.workflow_metadata or {}
        chats.append({
            "chat_id": str(wf.id),
            "title": wf.name,
            "status": wf.status.value,
            "created_at": wf.created_at.isoformat() if wf.created_at else None,
            "intent": metadata.get("intent_type", "unknown"),
            "message_preview": metadata.get("user_message", "")[:100],
        })
    
    return {"chats": chats}


@router.delete("/{chat_id}")
async def delete_chat(chat_id: str, db: AsyncSession = Depends(get_db)):
    """Delete a chat (workflow) and all its tasks"""
    try:
        wf_uuid = uuid.UUID(chat_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid chat_id format")
    
    result = await db.execute(select(Workflow).where(Workflow.id == wf_uuid))
    workflow = result.scalar_one_or_none()
    
    if not workflow:
        raise HTTPException(status_code=404, detail="Chat not found")
    
    # Delete workflow (cascade deletes tasks due to relationship)
    await db.delete(workflow)
    await db.commit()
    
    return {"status": "deleted", "chat_id": chat_id}
