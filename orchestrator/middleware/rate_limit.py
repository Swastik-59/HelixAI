"""
Rate Limiting Middleware for HelixAI

Implements per-IP rate limiting with configurable limits per endpoint.
Uses in-memory storage (suitable for single-instance deployment).
For distributed deployments, switch to Redis-based storage.
"""

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Optional, Callable
from fastapi import Request, Response, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.status import HTTP_429_TOO_MANY_REQUESTS
import asyncio


@dataclass
class RateLimitConfig:
    """Configuration for rate limiting"""
    requests_per_minute: int = 60  # Default: 60 requests/minute
    requests_per_second: int = 10  # Burst limit
    enabled: bool = True


@dataclass
class ClientBucket:
    """Token bucket for rate limiting"""
    tokens: float = 10.0
    last_update: float = field(default_factory=time.time)
    minute_requests: int = 0
    minute_start: float = field(default_factory=time.time)


class RateLimiter:
    """
    Token bucket rate limiter with per-minute limits.
    
    Uses a hybrid approach:
    - Token bucket for burst control (requests_per_second)
    - Sliding window for sustained rate (requests_per_minute)
    """
    
    # Maximum number of client buckets to prevent memory exhaustion
    MAX_BUCKETS = 10000
    
    def __init__(self):
        self.buckets: Dict[str, ClientBucket] = defaultdict(ClientBucket)
        self.config = RateLimitConfig()
        
        # Endpoint-specific overrides (more restrictive for expensive operations)
        self.endpoint_limits: Dict[str, RateLimitConfig] = {
            "/api/v1/chat/send": RateLimitConfig(requests_per_minute=30, requests_per_second=5),
            "/api/v1/workflows": RateLimitConfig(requests_per_minute=100, requests_per_second=20),
        }
        
        # Endpoints to skip rate limiting entirely
        self.skip_paths = {
            "/api/v1/rag/upload",
            "/api/v1/rag/upload/files",
            "/api/v1/admin/",
            "/health",
            "/metrics",
            "/api/v1/workers/",  # Worker heartbeats should not be limited
        }
        
        # Cleanup task
        self._cleanup_task: Optional[asyncio.Task] = None
    
    def get_config_for_path(self, path: str) -> RateLimitConfig:
        """Get rate limit config for a specific path"""
        # Check for exact match first
        if path in self.endpoint_limits:
            return self.endpoint_limits[path]
        
        # Check for prefix matches
        for endpoint, config in self.endpoint_limits.items():
            if path.startswith(endpoint):
                return config
        
        return self.config
    
    def _get_client_key(self, request: Request) -> str:
        """Extract client identifier from request"""
        # Use X-Forwarded-For if behind proxy, otherwise use client host
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            # Take the first IP in the chain
            return forwarded.split(",")[0].strip()
        
        return request.client.host if request.client else "unknown"
    
    def check_rate_limit(self, request: Request) -> tuple[bool, Dict[str, str]]:
        """
        Check if request is within rate limits.
        
        Returns:
            (allowed: bool, headers: dict) - Whether request is allowed and rate limit headers
        """
        path = request.url.path
        
        # Skip rate limiting for certain paths
        for skip_path in self.skip_paths:
            if path.startswith(skip_path):
                return True, {}
        
        client_key = self._get_client_key(request)
        config = self.get_config_for_path(path)
        
        if not config.enabled:
            return True, {}
        
        # Prevent memory exhaustion - evict oldest bucket if at max
        if client_key not in self.buckets and len(self.buckets) >= self.MAX_BUCKETS:
            # Evict oldest bucket (earliest last_update)
            oldest_key = min(self.buckets.keys(), key=lambda k: self.buckets[k].last_update)
            del self.buckets[oldest_key]
        
        bucket = self.buckets[client_key]
        now = time.time()
        
        # Update token bucket
        elapsed = now - bucket.last_update
        bucket.tokens = min(
            config.requests_per_second,
            bucket.tokens + elapsed * config.requests_per_second
        )
        bucket.last_update = now
        
        # Check minute window
        if now - bucket.minute_start >= 60:
            bucket.minute_requests = 0
            bucket.minute_start = now
        
        # Calculate remaining
        remaining_burst = int(bucket.tokens)
        remaining_minute = config.requests_per_minute - bucket.minute_requests
        
        headers = {
            "X-RateLimit-Limit": str(config.requests_per_minute),
            "X-RateLimit-Remaining": str(max(0, remaining_minute)),
            "X-RateLimit-Reset": str(int(bucket.minute_start + 60)),
        }
        
        # Check limits
        if bucket.tokens < 1:
            headers["Retry-After"] = str(int(1 / config.requests_per_second))
            return False, headers
        
        if bucket.minute_requests >= config.requests_per_minute:
            headers["Retry-After"] = str(int(bucket.minute_start + 60 - now))
            return False, headers
        
        # Consume token
        bucket.tokens -= 1
        bucket.minute_requests += 1
        
        return True, headers
    
    async def cleanup_old_buckets(self):
        """Periodically cleanup old client buckets to prevent memory leaks"""
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            now = time.time()
            stale_keys = [
                key for key, bucket in self.buckets.items()
                if now - bucket.last_update > 600  # 10 minutes idle
            ]
            for key in stale_keys:
                del self.buckets[key]
    
    def start_cleanup(self):
        """Start the cleanup background task"""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self.cleanup_old_buckets())
    
    def stop_cleanup(self):
        """Stop the cleanup background task"""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            self._cleanup_task = None


# Global rate limiter instance
rate_limiter = RateLimiter()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    FastAPI middleware for rate limiting.
    
    Applies rate limits to all incoming requests based on client IP.
    Skips rate limiting for health checks and metrics endpoints.
    """
    
    # Paths to skip rate limiting
    SKIP_PATHS = {"/health", "/metrics", "/", "/docs", "/openapi.json", "/redoc"}
    
    # Path prefixes to skip rate limiting
    SKIP_PREFIXES = [
        "/api/v1/rag/upload",
        "/api/v1/admin/",
        "/api/v1/workers/",
    ]
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path

        # Local desktop/dev traffic can be very chatty (polling + SSE fallbacks).
        # Avoid throttling localhost to prevent UI stalls from repeated 429s.
        client_host = request.client.host if request.client else None
        if client_host in {"127.0.0.1", "::1"}:
            return await call_next(request)
        
        # Handle CORS preflight requests
        if request.method == "OPTIONS":
            return await call_next(request)
        
        # Skip rate limiting for certain paths
        if path in self.SKIP_PATHS:
            return await call_next(request)
        
        # Skip rate limiting for certain path prefixes
        for prefix in self.SKIP_PREFIXES:
            if path.startswith(prefix):
                return await call_next(request)
        
        # Check rate limit
        allowed, headers = rate_limiter.check_rate_limit(request)
        
        if not allowed:
            response = Response(
                content='{"detail": "Rate limit exceeded. Please slow down."}',
                status_code=HTTP_429_TOO_MANY_REQUESTS,
                media_type="application/json"
            )
            # Add CORS headers for rate limited responses
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Methods"] = "*"
            response.headers["Access-Control-Allow-Headers"] = "*"
            for key, value in headers.items():
                response.headers[key] = value
            return response
        
        # Process request
        response = await call_next(request)
        
        # Add rate limit headers to response
        for key, value in headers.items():
            response.headers[key] = value
        
        return response
