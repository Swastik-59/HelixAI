"""
LLM Client supporting multiple providers (Ollama, OpenAI, Together, vLLM)
Optimized for local models on 8GB GPU (RTX 4060)

Recommended models for 8GB VRAM:
  - phi3:mini (3.8B) - Fast, good quality, ~4GB VRAM
  - mistral:7b-instruct-q4_0 (7B quantized) - Best quality/speed balance, ~5GB VRAM  
  - llama3.2:3b (3B) - Fast, new Llama architecture, ~3GB VRAM
  - qwen2.5:7b-instruct-q4_0 (7B quantized) - Strong multilingual, ~5GB VRAM
  - gemma2:2b (2B) - Very fast, good for simple tasks, ~2GB VRAM
"""
import httpx
import json
from typing import Dict, Any, Optional, AsyncGenerator, List
from enum import Enum
import os


# Recommended models for 8GB GPU (sorted by quality)
RECOMMENDED_MODELS_8GB = [
    "mistral:7b-instruct-q4_0",  # Best balance of quality/speed
    "phi3:mini",                  # Microsoft's efficient model
    "llama3.2:3b",                # Latest Llama, very capable
    "qwen2.5:7b-instruct-q4_0",   # Strong reasoning
    "gemma2:2b",                  # Fast for simple tasks
]

# Fallback chain - try these in order if primary fails
FALLBACK_MODELS = [
    "llama3.2:3b",
    "llama3:latest",   # Common default
    "llama3",          # Without tag
    "phi3:mini", 
    "gemma2:2b",
]


class LLMProvider(str, Enum):
    OLLAMA = "ollama"
    OPENAI = "openai"
    TOGETHER = "together"
    VLLM = "vllm"


class MultiModelConfig:
    """Configuration for multiple LLM models from environment variables
    
    Supports up to 5 model slots. If only one model is available,
    it will be used for all slots to enable multi-instance processing.
    """
    
    def __init__(self):
        self.default_model = os.getenv("LLM_MODEL", "llama3")
        
        # Load additional models (LLM_MODEL_1 through LLM_MODEL_5)
        # If not specified, default to the main model (enables multi-instance of same model)
        self.models = {
            "default": self.default_model,
            "1": os.getenv("LLM_MODEL_1", self.default_model),
            "2": os.getenv("LLM_MODEL_2", self.default_model),
            "3": os.getenv("LLM_MODEL_3", self.default_model),
            "4": os.getenv("LLM_MODEL_4", self.default_model),
            "5": os.getenv("LLM_MODEL_5", self.default_model),
        }
        
        # Friendly names for display
        self.model_names = {
            "default": os.getenv("LLM_MODEL_NAME", self._get_friendly_name(self.default_model)),
            "1": os.getenv("LLM_MODEL_1_NAME", self._get_friendly_name(self.models["1"])),
            "2": os.getenv("LLM_MODEL_2_NAME", self._get_friendly_name(self.models["2"])),
            "3": os.getenv("LLM_MODEL_3_NAME", self._get_friendly_name(self.models["3"])),
            "4": os.getenv("LLM_MODEL_4_NAME", self._get_friendly_name(self.models["4"])),
            "5": os.getenv("LLM_MODEL_5_NAME", self._get_friendly_name(self.models["5"])),
        }
        
        # Task type to model mapping
        self.role_mapping = {
            "planner": os.getenv("LLM_MODEL_PLANNER", "1"),
            "coder": os.getenv("LLM_MODEL_CODER", "2"),
            "analyst": os.getenv("LLM_MODEL_ANALYST", "3"),
            "writer": os.getenv("LLM_MODEL_WRITER", "4"),
            "researcher": os.getenv("LLM_MODEL_RESEARCHER", "5"),
            "default": os.getenv("LLM_MODEL_DEFAULT_ROLE", "default"),
        }
    
    def _get_friendly_name(self, model: str) -> str:
        """Get a friendly display name for a model"""
        # Extract base name without version tags
        name = model.split(":")[0] if ":" in model else model
        # Capitalize and clean up
        return name.replace("-", " ").replace("_", " ").title()
    
    def get_model(self, role: Optional[str] = None) -> str:
        """Get the appropriate model for a given role/task type"""
        if role is None:
            return self.default_model
        
        # Check if role has a specific model assignment
        model_key = self.role_mapping.get(role.lower(), "default")
        
        # If model_key is a number (1-5), get that model
        if model_key in self.models:
            return self.models[model_key]
        
        # Otherwise use default
        return self.default_model
    
    def get_model_name(self, role: Optional[str] = None) -> str:
        """Get the friendly name for the model assigned to a role"""
        if role is None:
            return self.model_names["default"]
        
        model_key = self.role_mapping.get(role.lower(), "default")
        if model_key in self.model_names:
            return self.model_names[model_key]
        return self.model_names["default"]
    
    def get_model_info(self, role: Optional[str] = None) -> Dict[str, str]:
        """Get full model info for a role"""
        model_key = "default"
        if role:
            model_key = self.role_mapping.get(role.lower(), "default")
        
        return {
            "model": self.models.get(model_key, self.default_model),
            "name": self.model_names.get(model_key, "AI"),
            "role": role or "default",
            "slot": model_key,
        }
    
    def get_all_models(self) -> List[str]:
        """Get list of all unique configured models"""
        return list(set(self.models.values()))
    
    def get_all_slots(self) -> List[Dict[str, str]]:
        """Get info for all model slots"""
        return [
            {"slot": k, "model": v, "name": self.model_names.get(k, v)}
            for k, v in self.models.items()
        ]
    
    def __repr__(self) -> str:
        return f"MultiModelConfig(default={self.default_model}, models={self.models})"


# Global multi-model config instance
_multi_model_config: Optional[MultiModelConfig] = None

def get_multi_model_config() -> MultiModelConfig:
    """Get or create the multi-model configuration"""
    global _multi_model_config
    if _multi_model_config is None:
        _multi_model_config = MultiModelConfig()
    return _multi_model_config


class LLMClient:
    """Unified LLM client with multiple backend support"""
    
    def __init__(
        self,
        provider: LLMProvider = LLMProvider.OLLAMA,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: str = "llama3",  # Default model
        timeout: int = 120,
        fallback_models: Optional[List[str]] = None,
        role: Optional[str] = None  # Role for multi-model selection
    ):
        self.provider = provider
        self.timeout = timeout
        self.role = role
        
        # Multi-model support: if no model specified, use config
        self.multi_config = get_multi_model_config()
        if model == "llama3" or model is None:  # Default, use config
            self.model = self.multi_config.get_model(role)
        else:
            self.model = model
        
        # Build fallback chain from configured models
        if fallback_models:
            self.fallback_models = fallback_models
        else:
            # Use configured models as fallbacks, then standard fallbacks
            configured = self.multi_config.get_all_models()
            self.fallback_models = configured + [m for m in FALLBACK_MODELS if m not in configured]
        
        # Set base URL based on provider
        if base_url:
            self.base_url = base_url
        elif provider == LLMProvider.OLLAMA:
            self.base_url = "http://localhost:11434"
        elif provider == LLMProvider.OPENAI:
            self.base_url = "https://api.openai.com/v1"
        elif provider == LLMProvider.TOGETHER:
            self.base_url = "https://api.together.xyz/v1"
        elif provider == LLMProvider.VLLM:
            self.base_url = "http://localhost:8000/v1"
        
        self.api_key = api_key
        self.client = httpx.AsyncClient(timeout=timeout)
    
    async def list_models(self) -> List[str]:
        """List available models (Ollama only)"""
        if self.provider != LLMProvider.OLLAMA:
            return []
        
        try:
            response = await self.client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
            data = response.json()
            return [m["name"] for m in data.get("models", [])]
        except Exception as e:
            print(f"⚠️ Failed to list models: {e}")
            return []
    
    async def ensure_model(self) -> bool:
        """Check if model exists, try fallbacks if not"""
        if self.provider != LLMProvider.OLLAMA:
            return True
        
        available = await self.list_models()
        
        # Check primary model
        if self.model in available or any(self.model in m for m in available):
            return True
        
        # Try fallback models
        for fallback in self.fallback_models:
            if fallback in available or any(fallback in m for m in available):
                print(f"⚠️ Model {self.model} not found, using fallback: {fallback}")
                self.model = fallback
                return True
        
        print(f"❌ No suitable model found. Available: {available}")
        print(f"   Install with: ollama pull {self.model}")
        return False
    
    async def generate_with_fallback(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        max_retries: int = 3,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Generate completion with automatic fallback to alternative models.
        
        If the primary model fails, tries fallback models in sequence.
        Returns the first successful result or final error.
        """
        original_model = self.model
        attempted_models = []
        last_error = None
        
        # Build model list: primary first, then fallbacks
        models_to_try = [self.model] + [m for m in self.fallback_models if m != self.model]
        
        for model in models_to_try[:max_retries + 1]:  # +1 for primary
            self.model = model
            attempted_models.append(model)
            
            try:
                result = await self.generate(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs
                )
                
                # Check if generation succeeded
                if result.get("text") and not result.get("error"):
                    # Add fallback info if we switched models
                    if model != original_model:
                        result["fallback_used"] = True
                        result["original_model"] = original_model
                        result["attempted_models"] = attempted_models
                        print(f"✅ Fallback successful: {original_model} → {model}")
                    return result
                
                # Generation returned error
                last_error = result.get("error", "Empty response")
                print(f"⚠️ Model {model} failed: {last_error}")
                
            except Exception as e:
                last_error = str(e)
                print(f"⚠️ Model {model} exception: {e}")
        
        # All models failed
        self.model = original_model  # Restore original
        return {
            "text": "",
            "error": f"All models failed. Last error: {last_error}",
            "attempted_models": attempted_models,
            "model": original_model,
            "provider": self.provider
        }
    
    async def chat_generate_with_fallback(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        max_retries: int = 3,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Chat completion with automatic fallback to alternative models.
        """
        original_model = self.model
        attempted_models = []
        last_error = None
        
        models_to_try = [self.model] + [m for m in self.fallback_models if m != self.model]
        
        for model in models_to_try[:max_retries + 1]:
            self.model = model
            attempted_models.append(model)
            
            try:
                result = await self.chat_generate(
                    messages=messages,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs
                )
                
                if result.get("text") and not result.get("error"):
                    if model != original_model:
                        result["fallback_used"] = True
                        result["original_model"] = original_model
                        result["attempted_models"] = attempted_models
                        print(f"✅ Fallback successful: {original_model} → {model}")
                    return result
                
                last_error = result.get("error", "Empty response")
                print(f"⚠️ Model {model} failed: {last_error}")
                
            except Exception as e:
                last_error = str(e)
                print(f"⚠️ Model {model} exception: {e}")
        
        self.model = original_model
        return {
            "text": "",
            "error": f"All models failed. Last error: {last_error}",
            "attempted_models": attempted_models,
            "model": original_model,
            "provider": self.provider
        }
    
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> Dict[str, Any]:
        """Generate completion (non-streaming)"""
        
        if self.provider == LLMProvider.OLLAMA:
            return await self._generate_ollama(prompt, system_prompt, temperature, max_tokens, **kwargs)
        elif self.provider in [LLMProvider.OPENAI, LLMProvider.TOGETHER, LLMProvider.VLLM]:
            return await self._generate_openai_compatible(prompt, system_prompt, temperature, max_tokens, **kwargs)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
    
    async def chat_generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> Dict[str, Any]:
        """Generate completion with full messages array (chat format)"""
        
        if self.provider == LLMProvider.OLLAMA:
            return await self._chat_ollama(messages, system_prompt, temperature, max_tokens, **kwargs)
        elif self.provider in [LLMProvider.OPENAI, LLMProvider.TOGETHER, LLMProvider.VLLM]:
            return await self._chat_openai_compatible(messages, system_prompt, temperature, max_tokens, **kwargs)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
    
    async def _chat_ollama(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> Dict[str, Any]:
        """Ollama chat API with messages array"""
        url = f"{self.base_url}/api/chat"
        
        # Build messages array
        chat_messages = []
        if system_prompt:
            chat_messages.append({"role": "system", "content": system_prompt})
        chat_messages.extend(messages)
        
        payload = {
            "model": self.model,
            "messages": chat_messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }
        
        try:
            response = await self.client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
            
            return {
                "text": data.get("message", {}).get("content", ""),
                "model": self.model,
                "provider": self.provider,
                "tokens_used": {
                    "prompt": data.get("prompt_eval_count", 0),
                    "completion": data.get("eval_count", 0),
                    "total": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
                },
                "metadata": {
                    "total_duration": data.get("total_duration", 0),
                    "load_duration": data.get("load_duration", 0),
                }
            }
        except Exception as e:
            return {
                "text": "",
                "error": str(e),
                "model": self.model,
                "provider": self.provider
            }
    
    async def _chat_openai_compatible(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> Dict[str, Any]:
        """OpenAI-compatible chat API"""
        url = f"{self.base_url}/chat/completions"
        
        chat_messages = []
        if system_prompt:
            chat_messages.append({"role": "system", "content": system_prompt})
        chat_messages.extend(messages)
        
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        payload = {
            "model": self.model,
            "messages": chat_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        
        try:
            response = await self.client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            
            choice = data.get("choices", [{}])[0]
            usage = data.get("usage", {})
            
            return {
                "text": choice.get("message", {}).get("content", ""),
                "model": self.model,
                "provider": self.provider,
                "tokens_used": {
                    "prompt": usage.get("prompt_tokens", 0),
                    "completion": usage.get("completion_tokens", 0),
                    "total": usage.get("total_tokens", 0)
                }
            }
        except Exception as e:
            return {
                "text": "",
                "error": str(e),
                "model": self.model,
                "provider": self.provider
            }
    
    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Stream chat completion with messages array"""
        
        if self.provider == LLMProvider.OLLAMA:
            async for chunk in self._stream_chat_ollama(messages, system_prompt, temperature, max_tokens, **kwargs):
                yield chunk
        elif self.provider in [LLMProvider.OPENAI, LLMProvider.TOGETHER, LLMProvider.VLLM]:
            async for chunk in self._stream_chat_openai(messages, system_prompt, temperature, max_tokens, **kwargs):
                yield chunk
        else:
            yield {"error": f"Streaming not supported for provider: {self.provider}"}
    
    async def _stream_chat_ollama(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Ollama streaming chat"""
        url = f"{self.base_url}/api/chat"
        
        chat_messages = []
        if system_prompt:
            chat_messages.append({"role": "system", "content": system_prompt})
        chat_messages.extend(messages)
        
        payload = {
            "model": self.model,
            "messages": chat_messages,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }
        
        total_tokens = 0
        full_response = ""
        
        try:
            async with self.client.stream("POST", url, json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line:
                        try:
                            data = json.loads(line)
                            message = data.get("message", {})
                            token = message.get("content", "")
                            done = data.get("done", False)
                            
                            if token:
                                full_response += token
                                total_tokens += 1
                                yield {"type": "token", "token": token}
                            
                            if done:
                                yield {
                                    "type": "done",
                                    "full_response": full_response,
                                    "tokens_used": {
                                        "prompt": data.get("prompt_eval_count", 0),
                                        "completion": data.get("eval_count", total_tokens),
                                        "total": data.get("prompt_eval_count", 0) + total_tokens
                                    }
                                }
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield {"type": "error", "error": str(e)}
    
    async def _stream_chat_openai(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """OpenAI-compatible streaming chat"""
        url = f"{self.base_url}/chat/completions"
        
        chat_messages = []
        if system_prompt:
            chat_messages.append({"role": "system", "content": system_prompt})
        chat_messages.extend(messages)
        
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        payload = {
            "model": self.model,
            "messages": chat_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        
        full_response = ""
        total_tokens = 0
        
        try:
            async with self.client.stream("POST", url, json=payload, headers=headers) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            yield {
                                "type": "done",
                                "full_response": full_response,
                                "tokens_used": {"completion": total_tokens}
                            }
                            break
                        try:
                            data = json.loads(data_str)
                            delta = data.get("choices", [{}])[0].get("delta", {})
                            token = delta.get("content", "")
                            if token:
                                full_response += token
                                total_tokens += 1
                                yield {"type": "token", "token": token}
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield {"type": "error", "error": str(e)}
    
    async def _generate_ollama(
        self,
        prompt: str,
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> Dict[str, Any]:
        """Ollama-specific generation"""
        url = f"{self.base_url}/api/generate"
        
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }
        
        if system_prompt:
            payload["system"] = system_prompt
        
        try:
            response = await self.client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
            
            return {
                "text": data.get("response", ""),
                "model": self.model,
                "provider": self.provider,
                "tokens_used": {
                    "prompt": data.get("prompt_eval_count", 0),
                    "completion": data.get("eval_count", 0),
                    "total": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
                },
                "metadata": {
                    "total_duration": data.get("total_duration", 0),
                    "load_duration": data.get("load_duration", 0),
                }
            }
        except Exception as e:
            return {
                "text": "",
                "error": str(e),
                "model": self.model,
                "provider": self.provider
            }
    
    async def _generate_openai_compatible(
        self,
        prompt: str,
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> Dict[str, Any]:
        """OpenAI-compatible API (works for OpenAI, Together, vLLM)"""
        url = f"{self.base_url}/chat/completions"
        
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False
        }
        
        try:
            response = await self.client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            
            choice = data["choices"][0]
            usage = data.get("usage", {})
            
            return {
                "text": choice["message"]["content"],
                "model": data.get("model", self.model),
                "provider": self.provider,
                "tokens_used": {
                    "prompt": usage.get("prompt_tokens", 0),
                    "completion": usage.get("completion_tokens", 0),
                    "total": usage.get("total_tokens", 0)
                },
                "finish_reason": choice.get("finish_reason")
            }
        except Exception as e:
            return {
                "text": "",
                "error": str(e),
                "model": self.model,
                "provider": self.provider
            }
    
    async def stream_generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Generate completion with streaming - yields tokens as they arrive"""
        
        if self.provider == LLMProvider.OLLAMA:
            async for chunk in self._stream_ollama(prompt, system_prompt, temperature, max_tokens, **kwargs):
                yield chunk
        elif self.provider in [LLMProvider.OPENAI, LLMProvider.TOGETHER, LLMProvider.VLLM]:
            async for chunk in self._stream_openai_compatible(prompt, system_prompt, temperature, max_tokens, **kwargs):
                yield chunk
        else:
            yield {"error": f"Streaming not supported for provider: {self.provider}"}
    
    async def _stream_ollama(
        self,
        prompt: str,
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Ollama streaming generation"""
        url = f"{self.base_url}/api/generate"
        
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": True,  # Enable streaming
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }
        
        if system_prompt:
            payload["system"] = system_prompt
        
        total_tokens = 0
        full_response = ""
        
        try:
            async with self.client.stream("POST", url, json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line:
                        try:
                            data = json.loads(line)
                            token = data.get("response", "")
                            done = data.get("done", False)
                            
                            if token:
                                full_response += token
                                total_tokens += 1
                                yield {
                                    "type": "token",
                                    "token": token,
                                    "done": False
                                }
                            
                            if done:
                                yield {
                                    "type": "done",
                                    "done": True,
                                    "full_response": full_response,
                                    "model": self.model,
                                    "tokens_used": {
                                        "prompt": data.get("prompt_eval_count", 0),
                                        "completion": data.get("eval_count", total_tokens),
                                        "total": data.get("prompt_eval_count", 0) + data.get("eval_count", total_tokens)
                                    }
                                }
                                return
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield {
                "type": "error",
                "error": str(e),
                "done": True
            }
    
    async def _stream_openai_compatible(
        self,
        prompt: str,
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: int,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """OpenAI-compatible streaming (works for OpenAI, Together, vLLM)"""
        url = f"{self.base_url}/chat/completions"
        
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True
        }
        
        full_response = ""
        
        try:
            async with self.client.stream("POST", url, json=payload, headers=headers) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            yield {
                                "type": "done",
                                "done": True,
                                "full_response": full_response,
                                "model": self.model
                            }
                            return
                        
                        try:
                            data = json.loads(data_str)
                            delta = data.get("choices", [{}])[0].get("delta", {})
                            token = delta.get("content", "")
                            
                            if token:
                                full_response += token
                                yield {
                                    "type": "token",
                                    "token": token,
                                    "done": False
                                }
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield {
                "type": "error",
                "error": str(e),
                "done": True
            }
    
    async def close(self):
        """Close HTTP client"""
        await self.client.aclose()


# Convenience function for quick usage
async def generate_text(
    prompt: str,
    model: str = "llama3",
    provider: LLMProvider = LLMProvider.OLLAMA,
    **kwargs
) -> str:
    """Quick helper to generate text"""
    client = LLMClient(provider=provider, model=model)
    try:
        result = await client.generate(prompt, **kwargs)
        return result.get("text", "")
    finally:
        await client.close()
