"""
Request Validation Middleware for HelixAI

Provides input sanitization, size limits, and content validation.
"""

import re
from typing import Callable, Set
from fastapi import Request, Response, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_413_REQUEST_ENTITY_TOO_LARGE


class RequestValidationMiddleware(BaseHTTPMiddleware):
    """
    Middleware for validating and sanitizing incoming requests.
    
    Features:
    - Request body size limits
    - Content-Type validation
    - Basic input sanitization
    """
    
    # Maximum request body size (10MB default)
    MAX_BODY_SIZE = 10 * 1024 * 1024
    
    # Maximum body size for specific paths (file uploads can be larger - no limit)
    PATH_SIZE_LIMITS = {
        "/api/v1/rag/upload": 500 * 1024 * 1024,  # 500MB for file uploads
        "/api/v1/rag/upload/files": 500 * 1024 * 1024,  # 500MB for file uploads
        "/api/v1/chat/send": 1 * 1024 * 1024,     # 1MB for chat messages
    }
    
    # Allowed content types
    ALLOWED_CONTENT_TYPES: Set[str] = {
        "application/json",
        "multipart/form-data",
        "application/x-www-form-urlencoded",
        "text/plain",
    }
    
    # Paths that skip validation
    SKIP_PATHS = {"/health", "/metrics", "/", "/docs", "/openapi.json", "/redoc"}
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        
        # Skip validation for certain paths
        if path in self.SKIP_PATHS:
            return await call_next(request)
        
        # Skip validation for GET, OPTIONS, HEAD requests
        if request.method in ("GET", "OPTIONS", "HEAD"):
            return await call_next(request)
        
        # Check Content-Length
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                size = int(content_length)
                max_size = self._get_max_size(path)
                
                if size > max_size:
                    return Response(
                        content=f'{{"detail": "Request body too large. Maximum size: {max_size // (1024*1024)}MB"}}',
                        status_code=HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        media_type="application/json"
                    )
            except ValueError:
                pass
        
        # Validate Content-Type for requests with body
        content_type = request.headers.get("content-type", "")
        if content_length and int(content_length) > 0:
            # Extract base content type (without charset, boundary, etc.)
            base_content_type = content_type.split(";")[0].strip().lower()
            
            if base_content_type and base_content_type not in self.ALLOWED_CONTENT_TYPES:
                return Response(
                    content=f'{{"detail": "Unsupported Content-Type: {base_content_type}"}}',
                    status_code=HTTP_400_BAD_REQUEST,
                    media_type="application/json"
                )
        
        return await call_next(request)
    
    def _get_max_size(self, path: str) -> int:
        """Get maximum body size for a path"""
        for prefix, limit in self.PATH_SIZE_LIMITS.items():
            if path.startswith(prefix):
                return limit
        return self.MAX_BODY_SIZE


def sanitize_string(value: str, max_length: int = 10000) -> str:
    """
    Sanitize a string input.
    
    - Removes null bytes
    - Trims to max length
    - Strips leading/trailing whitespace
    """
    if not value:
        return value
    
    # Remove null bytes
    value = value.replace("\x00", "")
    
    # Trim to max length
    if len(value) > max_length:
        value = value[:max_length]
    
    # Strip whitespace
    value = value.strip()
    
    return value


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename to prevent path traversal attacks.
    
    - Removes directory separators
    - Removes special characters
    - Limits length
    """
    if not filename:
        return "unnamed"
    
    # Remove path separators and special chars
    filename = re.sub(r'[/\\:*?"<>|]', '_', filename)
    
    # Remove leading dots (hidden files)
    filename = filename.lstrip('.')
    
    # Limit length
    if len(filename) > 255:
        # Preserve extension
        parts = filename.rsplit('.', 1)
        if len(parts) == 2:
            name, ext = parts
            filename = name[:250] + '.' + ext[:4]
        else:
            filename = filename[:255]
    
    return filename or "unnamed"


def validate_uuid(value: str) -> bool:
    """Validate UUID format"""
    uuid_pattern = re.compile(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
        re.IGNORECASE
    )
    return bool(uuid_pattern.match(value))


def validate_url(value: str) -> bool:
    """Basic URL validation"""
    url_pattern = re.compile(
        r'^https?://'  # http:// or https://
        r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'  # domain
        r'localhost|'  # localhost
        r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'  # or IP
        r'(?::\d+)?'  # optional port
        r'(?:/?|[/?]\S+)$', re.IGNORECASE
    )
    return bool(url_pattern.match(value))
