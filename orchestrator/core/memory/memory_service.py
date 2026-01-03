"""
Long-Term Memory Service

Manages persistent memories stored in Qdrant vector database.
Supports different memory types:
- FACT: User facts (name, preferences, etc.)
- PREFERENCE: User preferences and settings
- SUMMARY: Conversation summaries
- CONTEXT: Important contextual information
- LEARNED: Things learned from conversations
"""

import os
import uuid
from datetime import datetime
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, asdict
from enum import Enum
import json

# Import embedder (reuse from RAG worker)
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))


class MemoryType(str, Enum):
    FACT = "fact"              # User facts (name, job, location)
    PREFERENCE = "preference"  # User preferences (likes, dislikes)
    SUMMARY = "summary"        # Conversation summaries
    CONTEXT = "context"        # Important context from conversations
    LEARNED = "learned"        # Things the AI learned about the user


@dataclass
class Memory:
    """A single memory entry"""
    id: str
    memory_type: MemoryType
    content: str
    source: str  # Where this memory came from (chat_id, manual, etc.)
    importance: float  # 0.0 to 1.0, higher = more important
    created_at: str
    last_accessed: str
    access_count: int
    metadata: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "memory_type": self.memory_type.value if isinstance(self.memory_type, MemoryType) else self.memory_type,
            "content": self.content,
            "source": self.source,
            "importance": self.importance,
            "created_at": self.created_at,
            "last_accessed": self.last_accessed,
            "access_count": self.access_count,
            "metadata": self.metadata
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Memory":
        return cls(
            id=data["id"],
            memory_type=MemoryType(data["memory_type"]) if isinstance(data["memory_type"], str) else data["memory_type"],
            content=data["content"],
            source=data.get("source", "unknown"),
            importance=data.get("importance", 0.5),
            created_at=data.get("created_at", datetime.utcnow().isoformat()),
            last_accessed=data.get("last_accessed", datetime.utcnow().isoformat()),
            access_count=data.get("access_count", 0),
            metadata=data.get("metadata", {})
        )


class MemoryService:
    """
    Long-Term Memory Service
    
    Uses Qdrant for vector storage and semantic search.
    Memories are embedded and can be retrieved by similarity.
    """
    
    COLLECTION_NAME = "helixai_memories"
    
    def __init__(self):
        self.embedder = None
        self.vector_store = None
        self._initialized = False
    
    async def initialize(self):
        """Initialize the memory service (lazy loading)"""
        if self._initialized:
            return
        
        try:
            from workers.rag_worker.embedder import Embedder
            from workers.rag_worker.vector_store import VectorStore
            
            self.embedder = Embedder()
            self.vector_store = VectorStore()
            
            # Create collection if not exists
            self.vector_store.create_collection(
                collection=self.COLLECTION_NAME,
                dimension=self.embedder.get_dimension()
            )
            
            self._initialized = True
            print(f"✅ Memory service initialized")
            
        except Exception as e:
            print(f"⚠️  Failed to initialize memory service: {e}")
            raise
    
    async def add_memory(
        self,
        content: str,
        memory_type: MemoryType,
        source: str = "conversation",
        importance: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Memory:
        """
        Add a new memory
        
        Args:
            content: The memory content
            memory_type: Type of memory (FACT, PREFERENCE, etc.)
            source: Where this memory came from
            importance: Importance score (0-1)
            metadata: Additional metadata
        
        Returns:
            The created Memory object
        """
        await self.initialize()
        
        import asyncio
        
        memory_id = str(uuid.uuid4())
        now = datetime.utcnow().isoformat()
        
        memory = Memory(
            id=memory_id,
            memory_type=memory_type,
            content=content,
            source=source,
            importance=importance,
            created_at=now,
            last_accessed=now,
            access_count=0,
            metadata=metadata or {}
        )
        
        # Generate embedding (sync operation, run in thread)
        embedding = await asyncio.to_thread(self.embedder.embed, content)
        
        # Store in Qdrant (sync operation, run in thread)
        await asyncio.to_thread(
            self.vector_store.upsert_vectors,
            collection=self.COLLECTION_NAME,
            ids=[memory_id],
            vectors=[embedding],
            payloads=[memory.to_dict()]
        )
        
        print(f"✅ Added memory [{memory_type.value}]: {content[:50]}...")
        return memory
    
    async def search_memories(
        self,
        query: str,
        limit: int = 5,
        memory_types: Optional[List[MemoryType]] = None,
        min_importance: float = 0.0
    ) -> List[Memory]:
        """
        Search for relevant memories
        
        Args:
            query: Search query
            limit: Maximum number of results
            memory_types: Filter by memory types
            min_importance: Minimum importance threshold
        
        Returns:
            List of matching memories
        """
        await self.initialize()
        
        import asyncio
        
        # Generate query embedding (sync operation, run in thread)
        query_embedding = await asyncio.to_thread(self.embedder.embed, query)
        
        # Build filter
        filters = {}
        if memory_types:
            filters["memory_type"] = {"$in": [mt.value for mt in memory_types]}
        if min_importance > 0:
            filters["importance"] = {"$gte": min_importance}
        
        # Search (sync operation, run in thread)
        results = await asyncio.to_thread(
            self.vector_store.search,
            query_vector=query_embedding,
            collection=self.COLLECTION_NAME,
            top_k=limit,
            filter_conditions=filters if filters else None
        )
        
        memories = []
        for result in results:
            try:
                memory = Memory.from_dict(result["payload"])
                memory.access_count += 1
                memory.last_accessed = datetime.utcnow().isoformat()
                memories.append(memory)
            except Exception as e:
                print(f"⚠️  Failed to parse memory: {e}")
        
        return memories
    
    async def get_memory(self, memory_id: str) -> Optional[Memory]:
        """Get a specific memory by ID"""
        await self.initialize()
        
        import asyncio
        
        result = await asyncio.to_thread(
            self.vector_store.get_by_id,
            collection=self.COLLECTION_NAME,
            id=memory_id
        )
        
        if result:
            return Memory.from_dict(result["payload"])
        return None
    
    async def update_memory(
        self,
        memory_id: str,
        content: Optional[str] = None,
        importance: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Optional[Memory]:
        """Update an existing memory"""
        await self.initialize()
        
        import asyncio
        
        memory = await self.get_memory(memory_id)
        if not memory:
            return None
        
        if content:
            memory.content = content
        if importance is not None:
            memory.importance = importance
        if metadata:
            memory.metadata.update(metadata)
        
        # Re-embed if content changed (sync operation, run in thread)
        embedding = await asyncio.to_thread(self.embedder.embed, memory.content)
        
        # Update in Qdrant (sync operation, run in thread)
        await asyncio.to_thread(
            self.vector_store.upsert_vectors,
            collection=self.COLLECTION_NAME,
            ids=[memory_id],
            vectors=[embedding],
            payloads=[memory.to_dict()]
        )
        
        return memory
    
    async def delete_memory(self, memory_id: str) -> bool:
        """Delete a memory"""
        await self.initialize()
        
        import asyncio
        
        try:
            await asyncio.to_thread(
                self.vector_store.delete_by_ids,
                collection=self.COLLECTION_NAME,
                ids=[memory_id]
            )
            return True
        except Exception as e:
            print(f"⚠️  Failed to delete memory: {e}")
            return False
    
    async def get_all_memories(
        self,
        memory_type: Optional[MemoryType] = None,
        limit: int = 100
    ) -> List[Memory]:
        """Get all memories, optionally filtered by type"""
        await self.initialize()
        
        import asyncio
        
        filters = {}
        if memory_type:
            filters["memory_type"] = memory_type.value
        
        results = await asyncio.to_thread(
            self.vector_store.scroll,
            collection=self.COLLECTION_NAME,
            limit=limit,
            filter_conditions=filters if filters else None
        )
        
        return [Memory.from_dict(r["payload"]) for r in results]
    
    async def get_relevant_context(
        self,
        conversation: List[Dict[str, str]],
        limit: int = 3
    ) -> str:
        """
        Get relevant memories for a conversation
        
        Args:
            conversation: Recent conversation messages
            limit: Max memories to include
        
        Returns:
            Formatted context string to inject into prompts
        """
        await self.initialize()
        
        # Build query from recent messages
        recent_text = " ".join([
            msg.get("content", "")[:200]
            for msg in conversation[-3:]
        ])
        
        if not recent_text.strip():
            return ""
        
        # Search for relevant memories
        memories = await self.search_memories(
            query=recent_text,
            limit=limit,
            min_importance=0.3
        )
        
        if not memories:
            return ""
        
        # Format as context
        context_parts = ["[Relevant memories about the user:]"]
        for mem in memories:
            type_label = mem.memory_type.value.upper()
            context_parts.append(f"- [{type_label}] {mem.content}")
        
        return "\n".join(context_parts)
    
    async def clear_all_memories(self) -> bool:
        """Delete all memories (use with caution!)"""
        await self.initialize()
        
        import asyncio
        
        try:
            # Recreate collection (sync operations, run in thread)
            await asyncio.to_thread(
                self.vector_store.client.delete_collection,
                self.COLLECTION_NAME
            )
            await asyncio.to_thread(
                self.vector_store.create_collection,
                collection=self.COLLECTION_NAME,
                dimension=self.embedder.get_dimension()
            )
            print("✅ All memories cleared")
            return True
        except Exception as e:
            print(f"⚠️  Failed to clear memories: {e}")
            return False


# Singleton instance
memory_service = MemoryService()


# Helper functions for extracting memories from conversations
async def extract_memories_from_message(
    user_message: str,
    assistant_response: str,
    chat_id: str
) -> List[Memory]:
    """
    Extract potential memories from a conversation exchange.
    Uses pattern matching and heuristics to identify memorable info.
    
    Args:
        user_message: The user's message
        assistant_response: The AI's response
        chat_id: ID of the chat session
    
    Returns:
        List of extracted memories
    """
    extracted = []
    
    # Patterns for fact extraction
    fact_patterns = [
        # "My name is X" / "I'm X"
        (r"(?:my name is|i'?m called|call me)\s+([A-Z][a-z]+)", MemoryType.FACT, "User's name is {0}"),
        # "I live in X" / "I'm from X"
        (r"(?:i live in|i'm from|i am from)\s+([A-Z][a-zA-Z\s]+)", MemoryType.FACT, "User lives in {0}"),
        # "I work as X" / "I'm a X"
        (r"(?:i work as|i'm a|i am a)\s+(\w+(?:\s+\w+)?)", MemoryType.FACT, "User works as {0}"),
        # "I like X" / "I love X"
        (r"(?:i (?:really )?(?:like|love|enjoy))\s+(.+?)(?:\.|,|$)", MemoryType.PREFERENCE, "User likes {0}"),
        # "I don't like X" / "I hate X"
        (r"(?:i (?:don't|do not|hate|dislike))\s+(.+?)(?:\.|,|$)", MemoryType.PREFERENCE, "User dislikes {0}"),
    ]
    
    import re
    user_lower = user_message.lower()
    
    for pattern, mem_type, template in fact_patterns:
        matches = re.findall(pattern, user_lower, re.IGNORECASE)
        for match in matches:
            content = template.format(match.strip())
            
            # Check if this memory already exists (deduplication)
            try:
                existing = await memory_service.search_memories(content, limit=1)
                if existing and existing[0].content.lower() == content.lower():
                    print(f"⏭️ Skipping duplicate memory: {content}")
                    continue
            except Exception as e:
                print(f"⚠️ Dedup check failed: {e}")
            
            memory = await memory_service.add_memory(
                content=content,
                memory_type=mem_type,
                source=f"chat:{chat_id}",
                importance=0.7 if mem_type == MemoryType.FACT else 0.5,
                metadata={"original_message": user_message[:200]}
            )
            extracted.append(memory)
    
    return extracted

async def auto_summarize_conversation(
    user_id: str, 
    conversation_id: str, 
    messages: List[Dict[str, Any]], 
    min_message_count: int = 20
) -> Optional[Memory]:
    """
    Automatically summarize a conversation when it gets too long
    
    Args:
        user_id: User identifier
        conversation_id: Conversation identifier
        messages: List of messages in the conversation
        min_message_count: Minimum messages before summarization (default 20)
    
    Returns:
        Memory object with the summary, or None if not summarized
    """
    if len(messages) < min_message_count:
        return None
    
    # Build conversation text
    conversation_text = []
    for msg in messages:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        conversation_text.append(f"{role}: {content}")
    
    full_text = "\n".join(conversation_text)
    
    # Use LLM to generate summary
    try:
        import httpx
        import os
        
        OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": "llama3",
                    "prompt": f"""Summarize this conversation in 2-3 sentences. Focus on key topics, decisions, and action items.

Conversation:
{full_text[:4000]}  

Summary:""",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            result = resp.json()
            summary_text = result.get("response", "").strip()
            
            if not summary_text:
                return None
            
            # Store as memory
            from orchestrator.core.memory import memory_service
            
            memory = await memory_service.add_memory(
                user_id=user_id,
                memory_type=MemoryType.SUMMARY,
                content=summary_text,
                source=f"auto_summary:{conversation_id}",
                importance=0.7,  # Summaries are moderately important
                metadata={
                    "conversation_id": conversation_id,
                    "message_count": len(messages),
                    "auto_generated": True,
                }
            )
            
            return memory
            
    except Exception as e:
        print(f"❌ Auto-summarization failed: {e}")
        return None