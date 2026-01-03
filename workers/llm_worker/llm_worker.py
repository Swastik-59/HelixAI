"""
Enhanced LLM Worker with real LLM integration and streaming support
Optimized for local Ollama models on 8GB GPU (RTX 4060)

Multi-model support:
  Configure in .env:
    LLM_MODEL=llama3         # Default model
    LLM_MODEL_1=mistral      # Alternative 1
    LLM_MODEL_2=qwen2.5      # Alternative 2
    LLM_MODEL_3=codellama    # Alternative 3 (e.g., for coding)
  
  Role-based assignment:
    LLM_MODEL_CODER=2        # Use model 2 for coding tasks
    LLM_MODEL_ANALYST=3      # Use model 3 for analysis

Recommended models (set via LLM_MODEL env var):
  - llama3 (default) - General purpose
  - mistral - Great reasoning
  - qwen2.5 - Strong multilingual
  - codellama - Code generation
"""
import asyncio
import os
import json
import httpx
import redis.asyncio as redis
from datetime import datetime
from typing import Dict, Any, Optional
from dotenv import load_dotenv
import time

# Load .env file
load_dotenv()

from workers.base.worker import BaseWorker
from workers.llm_worker.llm_client import LLMClient, LLMProvider, RECOMMENDED_MODELS_8GB

# Metrics - import from centralized monitoring
try:
    from orchestrator.monitoring.metrics import (
        LLM_TOKENS_TOTAL,
        LLM_GENERATION_DURATION
    )
    METRICS_AVAILABLE = True
except ImportError:
    METRICS_AVAILABLE = False
    print("⚠️ Prometheus metrics not available (orchestrator.monitoring.metrics import failed)")

# Ollama health check settings
OLLAMA_HEALTH_CHECK_INTERVAL = int(os.getenv("OLLAMA_HEALTH_CHECK_INTERVAL", "30"))  # seconds
OLLAMA_RECOVERY_WAIT = int(os.getenv("OLLAMA_RECOVERY_WAIT", "5"))  # seconds between retries


class EnhancedLLMWorker(BaseWorker):
    def __init__(self):
        super().__init__(worker_type="llm", capabilities=["llm"], health_port=8081)
        
        # Initialize LLM client with multi-model support
        provider = os.getenv("LLM_PROVIDER", "ollama")
        base_url = os.getenv("LLM_BASE_URL")
        api_key = os.getenv("LLM_API_KEY")
        
        # Import multi-model config
        from workers.llm_worker.llm_client import get_multi_model_config
        self.multi_config = get_multi_model_config()
        
        # Default client (will be switched based on task role)
        self.llm_client = LLMClient(
            provider=LLMProvider(provider),
            base_url=base_url,
            api_key=api_key,
            role=None  # Default model
        )
        
        # Cache of clients per role for quick switching
        self._role_clients: Dict[str, LLMClient] = {}
        self._provider = LLMProvider(provider)
        self._base_url = base_url
        self._api_key = api_key
        
        # Ollama health tracking
        self.ollama_healthy = True
        self.ollama_last_check = None
        self.ollama_base_url = base_url or "http://localhost:11434"
        
        # Redis for streaming tokens
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
        self.redis_client = None
        
        # Streaming mode (can be disabled)
        self.streaming_enabled = os.getenv("LLM_STREAMING", "true").lower() == "true"
        
        # Vision model support
        self.vision_model = os.getenv("VISION_MODEL", "llava:7b")
        self.vision_enabled = os.getenv("VISION_ENABLED", "true").lower() == "true"
        
        # Log multi-model configuration
        print(f"🧠 LLM Worker initialized with multi-model support")
        print(f"   Provider: {provider}")
        print(f"   Default model: {self.multi_config.default_model}")
        print(f"   Configured models: {self.multi_config.models}")
        print(f"   Vision model: {self.vision_model if self.vision_enabled else 'disabled'}")
        print(f"   Streaming: {'enabled' if self.streaming_enabled else 'disabled'}")
        print(f"   Health endpoint: http://0.0.0.0:{self.health_port}/health")
    
    def get_client_for_role(self, role: Optional[str] = None) -> LLMClient:
        """Get or create an LLM client for a specific role"""
        if role is None:
            return self.llm_client
        
        role_lower = role.lower()
        if role_lower not in self._role_clients:
            self._role_clients[role_lower] = LLMClient(
                provider=self._provider,
                base_url=self._base_url,
                api_key=self._api_key,
                role=role_lower
            )
            print(f"🔄 Created client for role '{role}' using model: {self._role_clients[role_lower].model}")
        
        return self._role_clients[role_lower]
    
    async def _ensure_redis(self):
        """Ensure Redis connection for streaming"""
        if self.redis_client is None:
            self.redis_client = await redis.from_url(self.redis_url)
        return self.redis_client
    
    async def _check_ollama_health(self) -> bool:
        """Check if Ollama is healthy and responsive"""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.ollama_base_url}/api/tags")
                self.ollama_healthy = resp.status_code == 200
                self.ollama_last_check = datetime.utcnow()
                return self.ollama_healthy
        except Exception as e:
            print(f"⚠️ Ollama health check failed: {e}")
            self.ollama_healthy = False
            self.ollama_last_check = datetime.utcnow()
            return False
    
    async def _wait_for_ollama(self, max_attempts: int = 10) -> bool:
        """Wait for Ollama to become available with exponential backoff"""
        for attempt in range(max_attempts):
            if await self._check_ollama_health():
                print(f"✅ Ollama is now available")
                return True
            
            wait_time = OLLAMA_RECOVERY_WAIT * (1.5 ** attempt)
            print(f"⏳ Waiting for Ollama... attempt {attempt + 1}/{max_attempts} (next check in {wait_time:.1f}s)")
            await asyncio.sleep(wait_time)
        
        return False
    
    async def check_health(self) -> Dict[str, Any]:
        """Override health check to include Ollama status"""
        base_health = await super().check_health()
        
        # Check Ollama if not recently checked
        if self.ollama_last_check is None or \
           (datetime.utcnow() - self.ollama_last_check).total_seconds() > OLLAMA_HEALTH_CHECK_INTERVAL:
            await self._check_ollama_health()
        
        base_health["ollama_healthy"] = self.ollama_healthy
        base_health["ollama_last_check"] = self.ollama_last_check.isoformat() if self.ollama_last_check else None
        base_health["model"] = self.llm_client.model
        base_health["provider"] = str(self.llm_client.provider)
        base_health["healthy"] = base_health["healthy"] and self.ollama_healthy
        
        return base_health
    
    async def is_ready(self) -> bool:
        """Worker is ready only if Ollama is healthy"""
        if not self.ollama_healthy:
            await self._check_ollama_health()
        return self.ollama_healthy
    
    async def _ensure_model_ready(self, client: Optional[LLMClient] = None):
        """Ensure model is available, with fallback"""
        target_client = client or self.llm_client
        model_key = f"_model_checked_{target_client.model}"
        
        if hasattr(self, model_key):
            return getattr(self, f"_model_ready_{target_client.model}", False)
        
        model_ready = await target_client.ensure_model()
        setattr(self, model_key, True)
        setattr(self, f"_model_ready_{target_client.model}", model_ready)
        
        if model_ready:
            print(f"✅ Using model: {target_client.model}")
        
        return model_ready
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute LLM task with real model and optional streaming"""
        input_data = task_data.get("input_data", {})
        
        # Check if this is a vision task (has images)
        images = input_data.get("images", [])
        if images and self.vision_enabled:
            print(f"🔀 Routing to vision execution path")
            return await self._execute_vision(task_data)
        
        # Get role for model selection (explicit llm_role preferred; fallback to older fields)
        role_raw = input_data.get("llm_role") or input_data.get("role") or input_data.get("specialist")
        role: Optional[str] = None
        if isinstance(role_raw, str):
            role = role_raw.strip().lower() or None

        client = self.get_client_for_role(role)

        # Get model info for display + proof (requested mapping)
        model_info = self.multi_config.get_model_info(role)
        model_display_name = model_info["name"]

        print(f"🧠 Executing LLM task with model: {client.model} ({model_display_name}) (role: {role or 'default'})")
        
        # Check Ollama health before processing
        if not await self._check_ollama_health():
            print("⚠️ Ollama is not available, waiting for recovery...")
            if not await self._wait_for_ollama():
                return {
                    "status": "error",
                    "error": "Ollama service is unavailable. Please ensure Ollama is running.",
                    "output_data": {},
                    "model_info": model_info,
                }
        
        # Ensure model is ready
        if not await self._ensure_model_ready(client):
            return {
                "status": "error",
                "error": f"No LLM model available. Install with: ollama pull {client.model}",
                "output_data": {},
                "model_info": model_info,
            }
        
        prompt = input_data.get("prompt", "")
        system_prompt = input_data.get("system_prompt")
        temperature = input_data.get("temperature", 0.7)
        max_tokens = input_data.get("max_tokens", 2048)
        conversation_context = input_data.get("context", "")
        messages_history = input_data.get("messages_history", [])
        
        # Get workflow_id for streaming channel
        workflow_id = task_data.get("workflow_id", "")
        task_id = task_data.get("task_id", "")
        
        if not prompt:
            return {
                "status": "error",
                "error": "No prompt provided",
                "output_data": {}
            }
        
        # Build messages array - prefer proper message objects
        messages = []
        if messages_history:
            # Use the properly formatted message history
            messages = list(messages_history)
        elif conversation_context:
            # Fallback: Parse context into messages (format: "role: content")
            for line in conversation_context.split("\n"):
                line = line.strip()
                if line.startswith("user:"):
                    messages.append({"role": "user", "content": line[5:].strip()})
                elif line.startswith("assistant:"):
                    messages.append({"role": "assistant", "content": line[10:].strip()})
        
        # Check for parent outputs (DAG propagation)
        parent_outputs = input_data.get("parent_outputs", {})
        parent_context = ""
        search_results_provided = False
        
        if parent_outputs:
            print(f"📥 Parent outputs received: {list(parent_outputs.keys())}")
            # Inject parent context into prompt
            context_parts = []
            for parent_id, parent_data in parent_outputs.items():
                print(f"   Parent {parent_id} data keys: {parent_data.keys() if isinstance(parent_data, dict) else type(parent_data)}")
                
                if isinstance(parent_data, dict):
                    # Handle web search results: {"results": [...], "reddit_discussions": [...], "query": "..."}
                    if "results" in parent_data:
                        search_results = parent_data["results"]
                        reddit_results = parent_data.get("reddit_discussions", [])
                        
                        if search_results:
                            search_results_provided = True
                            formatted_results = []
                            for i, r in enumerate(search_results[:5], 1):  # Top 5 results
                                title = r.get("title", "")
                                snippet = r.get("snippet", "")
                                url = r.get("url", "")
                                source = r.get("source", "web")
                                formatted_results.append(f"{i}. [{source.upper()}] {title}\n   {snippet}\n   Source: {url}")
                            context_parts.append(f"Web Search Results for '{parent_data.get('query', 'query')}':\n" + "\n\n".join(formatted_results))
                        
                        # Add Reddit community discussions if available
                        if reddit_results:
                            formatted_reddit = []
                            for i, r in enumerate(reddit_results[:3], 1):  # Top 3 Reddit posts
                                title = r.get("title", "")
                                snippet = r.get("snippet", "")
                                subreddit = r.get("subreddit", "reddit")
                                url = r.get("url", "")
                                formatted_reddit.append(f"{i}. r/{subreddit}: {title}\n   {snippet}\n   Link: {url}")
                            context_parts.append(f"\n🔸 Reddit Community Discussions:\n" + "\n\n".join(formatted_reddit))
                    
                    # Handle RAG search results with citations
                    elif "context" in parent_data and "citations" in parent_data:
                        # RAG search with structured citations
                        context_text = parent_data.get("context", "")
                        citations = parent_data.get("citations", [])
                        
                        if context_text:
                            search_results_provided = True
                            context_parts.append(f"📚 Retrieved from your documents:\n\n{context_text}")
                            
                            # Format citation references
                            if citations:
                                citation_refs = []
                                for cit in citations:
                                    citation_refs.append(
                                        f"  [{cit['number']}] {cit['filename']} (relevance: {cit['relevance_score']:.2f})"
                                    )
                                context_parts.append(f"\nSources:\n" + "\n".join(citation_refs))
                    
                    # Handle training data extraction results
                    elif "training_data" in parent_data:
                        stats = parent_data.get("stats", {})
                        context_parts.append(f"Training data extracted: {stats.get('total_examples', 0)} examples in {parent_data.get('format', 'unknown')} format")
                    
                    # Handle generic text output
                    elif "text" in parent_data:
                        context_parts.append(parent_data["text"])
                    
                    # Handle RAG results (legacy format): {"documents": [...], "answer": "..."}
                    elif "documents" in parent_data:
                        docs = parent_data.get("documents", [])
                        if docs:
                            doc_text = "\n".join([f"- {d}" for d in docs[:5]])
                            context_parts.append(f"Retrieved Documents:\n{doc_text}")
                    
                    # Fallback: stringify any other dict
                    else:
                        context_parts.append(f"Previous step output: {parent_data}")
            
            if context_parts:
                parent_context = "\n\n".join(context_parts)
                # Strong instruction to use the search results
                if search_results_provided:
                    # Check if this is RAG (document) context or web search
                    has_rag_context = any("📚 Retrieved from your documents" in p for p in context_parts)
                    
                    if has_rag_context:
                        prompt = f"""I have retrieved relevant information from your uploaded documents. Use this information to answer the question, and cite your sources using the reference numbers [1], [2], etc.

{parent_context}

Based on the above document excerpts, please answer this question: {prompt}

IMPORTANT: Include source citations like [1] or [2] in your answer when referencing specific information from the documents."""
                    else:
                        prompt = f"""I have searched the web and found the following information. You MUST use these search results to answer the question. Do not use your training data if it contradicts the search results.

If Reddit discussions are included, incorporate what real people think and their experiences/opinions where relevant.

{parent_context}

Based ONLY on the above search results and community discussions, please answer this question: {prompt}

IMPORTANT: If the search results contain factual information, use it. Do not say "I don't have access to real-time information" - you have the search results above!"""
                else:
                    prompt = f"Context from previous steps:\n{parent_context}\n\nUser Question: {prompt}"
                print(f"✅ Injected {len(context_parts)} context parts into prompt")
        
        # Add current user message
        messages.append({"role": "user", "content": prompt})
        
        # Log context info
        print(f"🧠 LLM Task - {len(messages)} total messages ({len(messages_history)} from history)")
        print(f"   Current prompt: {prompt[:80]}...")
        
        start_time = datetime.utcnow()
        
        # Use streaming if enabled
        if self.streaming_enabled and workflow_id:
            return await self._execute_streaming(
                workflow_id=workflow_id,
                task_id=task_id,
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                start_time=start_time,
                model_info=model_info,
                client=client  # Pass role-specific client
            )
        else:
            return await self._execute_non_streaming(
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                start_time=start_time,
                model_info=model_info,
                client=client  # Pass role-specific client
            )
    
    async def _execute_vision(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute vision task with LLaVA model"""
        input_data = task_data.get("input_data", {})
        images = input_data.get("images", [])
        prompt = input_data.get("prompt", "Describe this image in detail.")
        temperature = input_data.get("temperature", 0.7)
        
        if not images:
            return {
                "status": "error",
                "error": "No images provided for vision task",
                "output_data": {}
            }
        
        print(f"👁️ Vision task with {len(images)} image(s), model: {self.vision_model}")
        
        try:
            import httpx
            import base64
            from pathlib import Path
            
            # Process images - convert to base64 if they are file paths
            processed_images = []
            missing_images = []
            for img in images:
                if isinstance(img, str):
                    img_path = Path(img)
                    if img_path.exists() and img_path.is_file():
                        # Read file and encode to base64
                        try:
                            with open(img, "rb") as f:
                                img_data = base64.b64encode(f.read()).decode("utf-8")
                                processed_images.append(img_data)
                                print(f"✅ Loaded image: {img} ({len(img_data)} base64 chars)")
                        except Exception as e:
                            print(f"⚠️ Failed to read image {img}: {e}")
                            missing_images.append(img)
                    elif img.startswith('/') or img.startswith('.'):  
                        # Looks like a file path but doesn't exist
                        print(f"⚠️ Image file not found: {img}")
                        missing_images.append(img)
                    elif len(img) > 100 and '/' not in img:
                        # Likely already base64 encoded
                        processed_images.append(img)
                        print(f"✅ Using base64 image ({len(img)} chars)")
                    else:
                        print(f"⚠️ Invalid image reference: {img[:50]}...")
                        missing_images.append(img)
                else:
                    print(f"⚠️ Skipping invalid image type: {type(img)}")
            
            if not processed_images:
                error_msg = "No valid images to process."
                if missing_images:
                    error_msg += f" Missing files: {', '.join(missing_images[:3])}"
                    if len(missing_images) > 3:
                        error_msg += f"... and {len(missing_images) - 3} more"
                    error_msg += ". Please re-upload the images."
                return {
                    "status": "error",
                    "error": error_msg,
                    "output_data": {
                        "missing_images": missing_images
                    }
                }
            
            # Call Ollama vision API
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.ollama_base_url}/api/generate",
                    json={
                        "model": self.vision_model,
                        "prompt": prompt,
                        "images": processed_images,
                        "temperature": temperature,
                        "stream": False
                    }
                )
                response.raise_for_status()
                result = response.json()
                
                output_text = result.get("response", "")
                
                print(f"✅ Vision analysis complete: {len(output_text)} chars")
                
                return {
                    "status": "success",
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "output_data": {
                        "response": output_text,
                        "model": self.vision_model,
                        "image_count": len(processed_images)
                    },
                    "model_info": {
                        "name": self.vision_model,
                        "model": self.vision_model,
                        "provider": "ollama",
                        "role": "vision"
                    }
                }
        
        except Exception as e:
            print(f"❌ Vision task failed: {e}")
            return {
                "status": "error",
                "error": f"Vision analysis failed: {str(e)}",
                "output_data": {}
            }
    
    async def _execute_streaming(
        self,
        workflow_id: str,
        task_id: str,
        messages: list,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        start_time: datetime,
        model_info: Optional[Dict[str, Any]] = None,
        client: Optional[LLMClient] = None
    ) -> Dict[str, Any]:
        """Execute with streaming - publish tokens to Redis pub/sub"""
        llm = client or self.llm_client
        print(f"🌊 Streaming mode (model: {llm.model}) - publishing to channel: llm_stream:{workflow_id}")
        
        redis_client = await self._ensure_redis()
        channel = f"llm_stream:{workflow_id}"
        
        full_response = ""
        tokens_used = {}
        model_name = llm.model
        provider_name = str(llm.provider)
        
        # Publish stream start with model info
        await redis_client.publish(channel, json.dumps({
            "type": "start",
            "task_id": task_id,
            "model": model_name,
            "provider": provider_name
        }))
        
        try:
            async for chunk in llm.stream_chat(
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens
            ):
                if chunk.get("type") == "token":
                    token = chunk.get("token", "")
                    full_response += token
                    
                    # Publish token to Redis pub/sub with model info
                    await redis_client.publish(channel, json.dumps({
                        "type": "token",
                        "token": token,
                        "task_id": task_id,
                        "model": model_name
                    }))
                
                elif chunk.get("type") == "done":
                    full_response = chunk.get("full_response", full_response)
                    tokens_used = chunk.get("tokens_used", {})
                    
                    # Publish done signal with model info
                    await redis_client.publish(channel, json.dumps({
                        "type": "done",
                        "task_id": task_id,
                        "model": model_name,
                        "provider": provider_name
                    }))
                
                elif chunk.get("type") == "error":
                    error = chunk.get("error", "Unknown streaming error")
                    await redis_client.publish(channel, json.dumps({
                        "type": "error",
                        "error": error,
                        "task_id": task_id
                    }))
                    return {
                        "status": "error",
                        "error": error,
                        "output_data": {}
                    }
            
            end_time = datetime.utcnow()
            duration_seconds = (end_time - start_time).total_seconds()
            
            # Track metrics if available
            if METRICS_AVAILABLE:
                try:
                    # Track tokens
                    prompt_tokens = tokens_used.get("prompt", 0)
                    completion_tokens = tokens_used.get("completion", 0)
                    if prompt_tokens > 0:
                        LLM_TOKENS_TOTAL.labels(model=model_name, type="prompt").inc(prompt_tokens)
                    if completion_tokens > 0:
                        LLM_TOKENS_TOTAL.labels(model=model_name, type="completion").inc(completion_tokens)
                    
                    # Track generation duration
                    LLM_GENERATION_DURATION.labels(model=model_name).observe(duration_seconds)
                except Exception as e:
                    print(f"⚠️ Failed to record metrics: {e}")
            
            print(f"✅ LLM streamed {tokens_used.get('completion', 0)} tokens in {duration_seconds:.2f}s")
            print(f"   Preview: {full_response[:100]}...")
            
            return {
                "status": "success",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": {
                    "text": full_response,
                    "messages": messages,
                    "model_role": (model_info or {}).get("role") or "default",
                    "model_slot": (model_info or {}).get("slot"),
                    "model_name": (model_info or {}).get("name"),
                    "requested_model": (model_info or {}).get("model"),
                    "model": llm.model,
                    "provider": str(llm.provider),
                    "tokens": tokens_used,
                    "duration_seconds": (end_time - start_time).total_seconds(),
                    "streamed": True
                },
                "processed_at": end_time.isoformat(),
            }
            
        except Exception as e:
            print(f"❌ Streaming error: {e}")
            # Fall back to non-streaming
            return await self._execute_non_streaming(
                messages=messages,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                start_time=start_time,
                client=client
            )
    
    async def _execute_non_streaming(
        self,
        messages: list,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        start_time: datetime,
        model_info: Optional[Dict[str, Any]] = None,
        client: Optional[LLMClient] = None
    ) -> Dict[str, Any]:
        """Execute without streaming - uses fallback on failure"""
        llm = client or self.llm_client
        
        # Track generation timing
        generation_start = time.time()
        
        # Use fallback-enabled generation
        result = await llm.chat_generate_with_fallback(
            messages=messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=3  # Try up to 3 fallback models
        )
        end_time = datetime.utcnow()
        generation_duration = time.time() - generation_start
        
        # Check for errors
        if "error" in result:
            print(f"❌ LLM generation failed: {result['error']}")
            attempted = result.get("attempted_models", [])
            if attempted:
                print(f"   Attempted models: {attempted}")
            return {
                "status": "error",
                "error": result["error"],
                "attempted_models": attempted,
                "output_data": {}
            }
        
        # Successful completion
        generated_text = result.get("text", "")
        tokens_used = result.get("tokens_used", {})
        fallback_used = result.get("fallback_used", False)
        model_used = result.get("model", llm.model)
        
        # Track metrics if available
        if METRICS_AVAILABLE:
            try:
                # Estimate tokens if not provided (Ollama often doesn't return counts)
                prompt_tokens = tokens_used.get("prompt", 0)
                completion_tokens = tokens_used.get("completion", 0)
                
                # Fallback estimation if no token counts
                if completion_tokens == 0 and generated_text:
                    # Rough estimate: ~4 chars per token
                    completion_tokens = len(generated_text) // 4
                
                if prompt_tokens > 0:
                    LLM_TOKENS_TOTAL.labels(model=model_used, type="prompt").inc(prompt_tokens)
                if completion_tokens > 0:
                    LLM_TOKENS_TOTAL.labels(model=model_used, type="completion").inc(completion_tokens)
                
                # Track generation duration
                LLM_GENERATION_DURATION.labels(model=model_used).observe(generation_duration)
            except Exception as e:
                print(f"⚠️ Failed to record metrics: {e}")
        
        print(f"✅ LLM generated {tokens_used.get('completion', len(generated_text) // 4)} tokens in {generation_duration:.2f}s")
        if fallback_used:
            print(f"   ⚠️ Fallback used: {result.get('original_model')} → {result.get('model')}")
        print(f"   Preview: {generated_text[:100]}...")
        
        return {
            "status": "success",
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "output_data": {
                "text": generated_text,
                "messages": messages,
                "model_role": (model_info or {}).get("role") or "default",
                "model_slot": (model_info or {}).get("slot"),
                "model_name": (model_info or {}).get("name"),
                "requested_model": (model_info or {}).get("model"),
                "model": result.get("model"),
                "provider": str(result.get("provider")),
                "tokens": tokens_used,
                "duration_seconds": (end_time - start_time).total_seconds(),
                "streamed": False,
                "fallback_used": fallback_used,
                "original_model": result.get("original_model") if fallback_used else None,
            },
            "processed_at": end_time.isoformat(),
        }
    
    async def shutdown(self):
        """Clean shutdown"""
        if self.redis_client:
            await self.redis_client.close()
        await self.llm_client.close()
        await super().shutdown()


if __name__ == "__main__":
    asyncio.run(EnhancedLLMWorker().start())
