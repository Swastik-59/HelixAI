"""
Memory API Routes

Endpoints for managing long-term memory:
- Add memories
- Search memories
- Get/Update/Delete individual memories
- Memory browser

IMPORTANT: Route order matters! Static paths must come before dynamic paths.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from datetime import datetime

from orchestrator.core.memory.memory_service import (
    memory_service, Memory, MemoryType, extract_memories_from_message
)

router = APIRouter(prefix="/memory", tags=["memory"])


# ======================== Pydantic Models ========================

class MemoryCreate(BaseModel):
    """Request to create a new memory"""
    content: str = Field(..., min_length=1, max_length=2000)
    memory_type: str = Field(default="fact", description="Type: fact, preference, summary, context, learned")
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    source: str = Field(default="manual")
    metadata: Optional[Dict[str, Any]] = None


class MemoryUpdate(BaseModel):
    """Request to update a memory"""
    content: Optional[str] = Field(None, max_length=2000)
    importance: Optional[float] = Field(None, ge=0.0, le=1.0)
    metadata: Optional[Dict[str, Any]] = None


class MemoryResponse(BaseModel):
    """Memory response"""
    id: str
    memory_type: str
    content: str
    source: str
    importance: float
    created_at: str
    last_accessed: str
    access_count: int
    metadata: Dict[str, Any]


class MemorySearchRequest(BaseModel):
    """Request to search memories"""
    query: str = Field(..., min_length=1)
    limit: int = Field(default=5, ge=1, le=50)
    memory_types: Optional[List[str]] = None
    min_importance: float = Field(default=0.0, ge=0.0, le=1.0)


class ExtractMemoriesRequest(BaseModel):
    """Request to extract memories from a conversation"""
    user_message: str
    assistant_response: str
    chat_id: str


# ======================== Static Routes First ========================
# These MUST come before /{memory_id} to avoid being caught by the dynamic route

@router.get("/stats")
async def get_memory_stats():
    """Get memory statistics"""
    try:
        all_memories = await memory_service.get_all_memories(limit=1000)
        
        type_counts = {}
        for mem in all_memories:
            t = mem.memory_type.value if isinstance(mem.memory_type, MemoryType) else mem.memory_type
            type_counts[t] = type_counts.get(t, 0) + 1
        
        avg_importance = sum(m.importance for m in all_memories) / len(all_memories) if all_memories else 0
        
        return {
            "total_memories": len(all_memories),
            "total": len(all_memories),
            "by_type": type_counts,
            "by_user": {},
            "average_importance": round(avg_importance, 2)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/search")
async def search_memories_get(
    query: Optional[str] = Query(None, description="Search query"),
    memory_type: Optional[str] = Query(None, description="Filter by type"),
    limit: int = Query(20, ge=1, le=100)
):
    """Search/list memories via GET (for frontend compatibility)"""
    try:
        # If no query, list all memories
        if not query:
            mem_type = MemoryType(memory_type) if memory_type else None
            memories = await memory_service.get_all_memories(
                memory_type=mem_type,
                limit=limit
            )
        else:
            # Semantic search
            mem_types = [MemoryType(memory_type)] if memory_type else None
            memories = await memory_service.search_memories(
                query=query,
                limit=limit,
                memory_types=mem_types
            )
        
        return {
            "memories": [m.to_dict() for m in memories],
            "count": len(memories)
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/types/list")
async def list_memory_types():
    """List available memory types"""
    return {
        "types": [
            {"value": t.value, "description": _get_type_description(t)}
            for t in MemoryType
        ]
    }


@router.post("/search", response_model=Dict[str, Any])
async def search_memories_post(request: MemorySearchRequest):
    """Search memories by semantic similarity (POST)"""
    try:
        mem_types = None
        if request.memory_types:
            mem_types = [MemoryType(t) for t in request.memory_types]
        
        memories = await memory_service.search_memories(
            query=request.query,
            limit=request.limit,
            memory_types=mem_types,
            min_importance=request.min_importance
        )
        
        return {
            "query": request.query,
            "memories": [m.to_dict() for m in memories],
            "count": len(memories)
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/extract")
async def extract_from_conversation(request: ExtractMemoriesRequest):
    """Extract and store memories from a conversation exchange"""
    try:
        memories = await extract_memories_from_message(
            user_message=request.user_message,
            assistant_response=request.assistant_response,
            chat_id=request.chat_id
        )
        return {
            "extracted": len(memories),
            "memories": [m.to_dict() for m in memories]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/clear")
async def clear_all_memories():
    """Clear all memories (use with caution!)"""
    success = await memory_service.clear_all_memories()
    if not success:
        raise HTTPException(status_code=500, detail="Failed to clear memories")
    return {"message": "All memories cleared"}


# ======================== List/Create Routes ========================

@router.get("/", response_model=Dict[str, Any])
async def list_memories(
    memory_type: Optional[str] = Query(None, description="Filter by type"),
    limit: int = Query(50, ge=1, le=200)
):
    """List all memories, optionally filtered by type"""
    try:
        mem_type = MemoryType(memory_type) if memory_type else None
        memories = await memory_service.get_all_memories(
            memory_type=mem_type,
            limit=limit
        )
        return {
            "memories": [m.to_dict() for m in memories],
            "count": len(memories)
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid memory type: {memory_type}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/", response_model=MemoryResponse)
async def create_memory(request: MemoryCreate):
    """Create a new memory"""
    try:
        mem_type = MemoryType(request.memory_type)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid memory type. Must be one of: {[t.value for t in MemoryType]}"
        )
    
    try:
        memory = await memory_service.add_memory(
            content=request.content,
            memory_type=mem_type,
            source=request.source,
            importance=request.importance,
            metadata=request.metadata
        )
        return MemoryResponse(**memory.to_dict())
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ======================== Dynamic Routes Last ========================

@router.get("/{memory_id}", response_model=MemoryResponse)
async def get_memory(memory_id: str):
    """Get a specific memory by ID"""
    memory = await memory_service.get_memory(memory_id)
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    return MemoryResponse(**memory.to_dict())


@router.patch("/{memory_id}", response_model=MemoryResponse)
async def update_memory(memory_id: str, request: MemoryUpdate):
    """Update a memory"""
    memory = await memory_service.update_memory(
        memory_id=memory_id,
        content=request.content,
        importance=request.importance,
        metadata=request.metadata
    )
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    return MemoryResponse(**memory.to_dict())


@router.delete("/{memory_id}")
async def delete_memory(memory_id: str):
    """Delete a memory"""
    success = await memory_service.delete_memory(memory_id)
    if not success:
        raise HTTPException(status_code=404, detail="Memory not found or could not be deleted")
    return {"message": "Memory deleted", "id": memory_id}


# ======================== Helpers ========================

def _get_type_description(mem_type: MemoryType) -> str:
    """Get description for a memory type"""
    descriptions = {
        MemoryType.FACT: "User facts like name, location, job",
        MemoryType.PREFERENCE: "User preferences, likes, dislikes",
        MemoryType.SUMMARY: "Conversation summaries",
        MemoryType.CONTEXT: "Important contextual information",
        MemoryType.LEARNED: "Things learned about the user"
    }
    return descriptions.get(mem_type, "")
