import redis.asyncio as redis
import json
import uuid
import asyncio
from typing import Optional, Dict, Any, List
from config.settings import settings

# Connection retry configuration
REDIS_MAX_RETRIES = 3
REDIS_RETRY_DELAY = 1.0  # seconds
REDIS_RETRY_BACKOFF = 2.0


class RedisQueue:
    def __init__(self, stream_name: Optional[str] = None):
        """
        Initialize Redis queue
        
        Args:
            stream_name: Specific stream name (e.g., "helixai:llm")
                        If None, defaults to "helixai:tasks"
        """
        self.redis_client: Optional[redis.Redis] = None
        self.stream_name = stream_name or "helixai:tasks"
        self.group_name = "workers"
        self._connected = False
        
    async def connect(self):
        """Initialize Redis connection with retry logic"""
        retry_count = 0
        last_error = None
        
        while retry_count < REDIS_MAX_RETRIES:
            try:
                self.redis_client = await redis.from_url(
                    settings.redis_url,
                    encoding="utf-8",
                    decode_responses=True
                )
                
                # Verify connection with PING
                await self.redis_client.ping()
                
                # Create consumer group if it doesn't exist
                try:
                    await self.redis_client.xgroup_create(
                        name=self.stream_name,
                        groupname=self.group_name,
                        id="0",
                        mkstream=True
                    )
                    print(f"✅ Created consumer group '{self.group_name}' for stream '{self.stream_name}'")
                except redis.ResponseError as e:
                    if "BUSYGROUP" in str(e):
                        print(f"✅ Consumer group '{self.group_name}' already exists for stream '{self.stream_name}'")
                    else:
                        raise
                
                self._connected = True
                return
                
            except Exception as e:
                last_error = e
                retry_count += 1
                if retry_count < REDIS_MAX_RETRIES:
                    delay = REDIS_RETRY_DELAY * (REDIS_RETRY_BACKOFF ** (retry_count - 1))
                    print(f"⚠️ Redis connection failed (attempt {retry_count}/{REDIS_MAX_RETRIES}): {e}")
                    print(f"   Retrying in {delay:.1f}s...")
                    await asyncio.sleep(delay)
        
        raise ConnectionError(f"Failed to connect to Redis after {REDIS_MAX_RETRIES} attempts: {last_error}")
    
    async def ensure_connected(self):
        """Ensure Redis connection is alive, reconnect if needed"""
        if not self._connected or not self.redis_client:
            await self.connect()
            return
        
        try:
            await self.redis_client.ping()
        except Exception as e:
            print(f"⚠️ Redis connection lost: {e}. Reconnecting...")
            self._connected = False
            await self.connect()
    
    async def disconnect(self):
        """Close Redis connection"""
        if self.redis_client:
            await self.redis_client.close()
            self._connected = False
    
    async def push_task(
        self, 
        task_id: str, 
        task_data: Dict[str, Any],
        stream_override: Optional[str] = None
    ) -> str:
        """
        Push a task to the Redis stream
        
        Args:
            task_id: UUID of the task
            task_data: Task payload (dict)
            stream_override: Override the default stream name
            
        Returns:
            Message ID from Redis
        """
        # Ensure connection is alive
        await self.ensure_connected()
            
        def sanitize(value):
            if value is None:
                return ""
            return str(value)

        message = {
            "task_id": sanitize(task_id),
            "task_type": sanitize(task_data.get("task_type")),
            "required_capability": sanitize(task_data.get("required_capability", "")),
            "workflow_id": sanitize(task_data.get("workflow_id")),
            "input_data": json.dumps(task_data.get("input_data", {})),
            "created_at": sanitize(task_data.get("created_at")),
        }
        
        target_stream = stream_override or self.stream_name
        
        message_id = await self.redis_client.xadd(
            name=target_stream,
            fields=message
        )
        
        print(f"📤 Pushed task {task_id} to stream '{target_stream}' with message_id: {message_id}")
        return message_id
    
    async def pull_task(self, worker_id: str, block: int = 5000) -> Optional[Dict[str, Any]]:
        """
        Pull a task from the Redis stream (blocking read)
        
        Args:
            worker_id: Unique identifier for this worker
            block: Milliseconds to block waiting for messages (default 5000ms)
            
        Returns:
            Task data dict or None
        """
        try:
            # Ensure connection is alive before pulling
            await self.ensure_connected()
            
            # XREADGROUP with blocking
            messages = await self.redis_client.xreadgroup(
                groupname=self.group_name,
                consumername=worker_id,
                streams={self.stream_name: ">"},
                count=1,
                block=block
            )
            
            if not messages:
                return None
            
            # Parse message
            stream_name, message_list = messages[0]
            message_id, message_data = message_list[0]
            
            # Parse the task
            task = {
                "message_id": message_id,
                "task_id": message_data.get("task_id"),
                "task_type": message_data.get("task_type"),
                "required_capability": message_data.get("required_capability", ""),
                "workflow_id": message_data.get("workflow_id"),
                "input_data": json.loads(message_data.get("input_data", "{}")),
                "created_at": message_data.get("created_at")
            }
            
            print(f"📥 Worker {worker_id} pulled task {task['task_id']} from stream '{stream_name}'")
            return task
            
        except redis.ConnectionError as e:
            print(f"⚠️ Redis connection error in pull_task: {e}. Will reconnect on next attempt.")
            self._connected = False
            return None
        except Exception as e:
            print(f"❌ Error pulling task from '{self.stream_name}': {e}")
            return None
    
    async def ack_task(self, message_id: str) -> bool:
        """
        Acknowledge task completion
        
        Args:
            message_id: Redis stream message ID
            
        Returns:
            True if acknowledged successfully
        """
        try:
            result = await self.redis_client.xack(
                self.stream_name,
                self.group_name,
                message_id
            )
            print(f"✅ Acknowledged message {message_id} in stream '{self.stream_name}'")
            return result > 0
        except Exception as e:
            print(f"❌ Error acknowledging task: {e}")
            return False
    
    async def get_pending_count(self) -> int:
        """Get count of pending tasks in the queue"""
        try:
            info = await self.redis_client.xpending(
                self.stream_name,
                self.group_name
            )
            return info['pending']
        except Exception as e:
            print(f"❌ Error getting pending count: {e}")
            return 0
    
    async def get_stream_length(self) -> int:
        """Get total number of messages in stream"""
        try:
            length = await self.redis_client.xlen(self.stream_name)
            return length
        except Exception as e:
            print(f"❌ Error getting stream length: {e}")
            return 0
    
    @staticmethod
    def get_stream_name_for_capability(capability: str) -> str:
        """
        Get stream name for a specific capability
        
        Args:
            capability: Worker capability (e.g., "llm", "rag", "tool")
            
        Returns:
            Stream name (e.g., "helixai:llm")
        """
        if not capability or capability == "default":
            return "helixai:tasks"
        
        # Normalize tool names to "tool" capability
        TOOL_NAMES = {
            "web_search", "web_scraper", "calculator", "code_executor", 
            "file_reader", "file_writer", "file_editor", "shell_command", 
            "shell", "extract_training_data"
        }
        if capability in TOOL_NAMES:
            capability = "tool"
        
        return f"helixai:{capability}"


# Global instance (for backward compatibility)
redis_queue = RedisQueue()