"""
Enhanced Error Messages

Provides user-friendly error messages for common failure scenarios.
Maps technical errors to actionable suggestions.
"""

from typing import Dict, Any, Optional
from dataclasses import dataclass


@dataclass
class EnhancedError:
    """Enhanced error with user-friendly message and suggestions"""
    code: str
    title: str
    message: str
    suggestions: list[str]
    technical_details: Optional[str] = None


ERROR_CATALOG = {
    # Worker errors
    "WORKER_OFFLINE": EnhancedError(
        code="WORKER_OFFLINE",
        title="Worker Unavailable",
        message="The requested worker is currently offline or not responding.",
        suggestions=[
            "Check that all workers are running (dummy, llm, tool, rag)",
            "Restart workers: python -m workers.<worker_name>.<worker_name>",
            "Verify Redis connection is active",
        ]
    ),
    
    # LLM errors
    "LLM_CONNECTION_FAILED": EnhancedError(
        code="LLM_CONNECTION_FAILED",
        title="Cannot Connect to LLM",
        message="Unable to connect to the local LLM service (Ollama).",
        suggestions=[
            "Check that Ollama is running: ollama serve",
            "Verify OLLAMA_URL in .env (default: http://localhost:11434)",
            "Try: curl http://localhost:11434/api/generate",
            "Install Ollama from https://ollama.ai if not installed",
        ]
    ),
    
    "LLM_MODEL_NOT_FOUND": EnhancedError(
        code="LLM_MODEL_NOT_FOUND",
        title="LLM Model Not Found",
        message="The requested model is not available in Ollama.",
        suggestions=[
            "Pull the model: ollama pull llama3",
            "List available models: ollama list",
            "Check LLM_MODEL in .env matches an installed model",
        ]
    ),
    
    # RAG errors
    "RAG_NO_DOCUMENTS": EnhancedError(
        code="RAG_NO_DOCUMENTS",
        title="No Documents Available",
        message="Tried to search documents but none are uploaded.",
        suggestions=[
            "Upload documents via the /rag/upload endpoint",
            "Check that documents were successfully indexed in Qdrant",
            "Verify Qdrant is running on port 6333",
        ]
    ),
    
    "QDRANT_CONNECTION_FAILED": EnhancedError(
        code="QDRANT_CONNECTION_FAILED",
        title="Vector Database Unavailable",
        message="Cannot connect to Qdrant vector database.",
        suggestions=[
            "Start Qdrant: docker run -p 6333:6333 qdrant/qdrant",
            "Or use Docker Compose: docker-compose up -d",
            "Verify Qdrant is accessible: curl http://localhost:6333/health",
        ]
    ),
    
    # Tool errors
    "TOOL_OFFLINE_MODE": EnhancedError(
        code="TOOL_OFFLINE_MODE",
        title="Offline Mode Active",
        message="Web tools (search, scraper) are disabled in offline mode.",
        suggestions=[
            "Disable offline mode by unsetting OFFLINE_MODE in .env",
            "Use local tools instead: code_executor, file_reader, RAG",
            "Offline mode auto-detects based on network connectivity",
        ]
    ),
    
    "TOOL_EXECUTION_FAILED": EnhancedError(
        code="TOOL_EXECUTION_FAILED",
        title="Tool Execution Error",
        message="The requested tool failed during execution.",
        suggestions=[
            "Check tool input parameters are valid",
            "Review worker logs for detailed error messages",
            "Verify tool dependencies are installed (see requirements.txt)",
        ]
    ),
    
    # Database errors
    "DB_CONNECTION_FAILED": EnhancedError(
        code="DB_CONNECTION_FAILED",
        title="Database Connection Error",
        message="Cannot connect to PostgreSQL database.",
        suggestions=[
            "Start PostgreSQL: docker-compose up -d postgres",
            "Check DATABASE_URL in .env",
            "Verify credentials: postgresql+asyncpg://helixai:helixai_pass@localhost:5432/helixai_db",
            "Test connection: psql -U helixai -h localhost helixai_db",
        ]
    ),
    
    # Redis errors
    "REDIS_CONNECTION_FAILED": EnhancedError(
        code="REDIS_CONNECTION_FAILED",
        title="Redis Connection Error",
        message="Cannot connect to Redis message broker.",
        suggestions=[
            "Start Redis: docker-compose up -d redis",
            "Check REDIS_URL in .env (default: redis://localhost:6379)",
            "Verify Redis is running: redis-cli ping",
        ]
    ),
    
    # Task errors
    "TASK_TIMEOUT": EnhancedError(
        code="TASK_TIMEOUT",
        title="Task Execution Timeout",
        message="Task exceeded maximum execution time.",
        suggestions=[
            "Reduce task complexity or break into smaller steps",
            "Increase timeout in worker configuration",
            "Check if worker is stuck (review logs)",
        ]
    ),
    
    "TASK_DEPENDENCY_FAILED": EnhancedError(
        code="TASK_DEPENDENCY_FAILED",
        title="Parent Task Failed",
        message="This task cannot run because a parent task failed.",
        suggestions=[
            "Review error from parent task",
            "Self-correction system should auto-generate recovery tasks",
            "Check workflow DAG for circular dependencies",
        ]
    ),
    
    # Configuration errors
    "ENV_MISSING": EnhancedError(
        code="ENV_MISSING",
        title="Environment Configuration Missing",
        message="Required environment variables are not set.",
        suggestions=[
            "Create .env file from template: cp .env.example .env",
            "Set DATABASE_URL, REDIS_URL, OLLAMA_URL",
            "Restart orchestrator after updating .env",
        ]
    ),
}


def get_enhanced_error(error_code: str, technical_details: Optional[str] = None) -> EnhancedError:
    """
    Get enhanced error message with suggestions
    
    Args:
        error_code: Error code from ERROR_CATALOG
        technical_details: Optional technical error message
    
    Returns:
        EnhancedError with user-friendly message
    """
    error = ERROR_CATALOG.get(error_code)
    
    if not error:
        # Generic fallback
        error = EnhancedError(
            code="UNKNOWN_ERROR",
            title="Unknown Error",
            message="An unexpected error occurred.",
            suggestions=[
                "Check orchestrator and worker logs for details",
                "Ensure all services are running (postgres, redis, ollama, qdrant)",
                "Try restarting the system: docker-compose restart",
            ]
        )
    
    if technical_details:
        error.technical_details = technical_details
    
    return error


def format_error_for_api(error: EnhancedError) -> Dict[str, Any]:
    """Format enhanced error for API response"""
    return {
        "error": {
            "code": error.code,
            "title": error.title,
            "message": error.message,
            "suggestions": error.suggestions,
            "technical_details": error.technical_details,
        }
    }


def format_error_for_user(error: EnhancedError) -> str:
    """Format enhanced error as readable text for chat UI"""
    lines = [
        f"❌ **{error.title}**",
        "",
        error.message,
        "",
        "💡 **Suggestions:**",
    ]
    
    for i, suggestion in enumerate(error.suggestions, 1):
        lines.append(f"{i}. {suggestion}")
    
    if error.technical_details:
        lines.extend([
            "",
            "🔧 **Technical Details:**",
            f"```\n{error.technical_details}\n```"
        ])
    
    return "\n".join(lines)


# Common error patterns for auto-detection
def detect_error_type(error_message: str) -> str:
    """Auto-detect error type from exception message"""
    error_message_lower = error_message.lower()
    
    if "connection" in error_message_lower:
        if "redis" in error_message_lower:
            return "REDIS_CONNECTION_FAILED"
        elif "postgres" in error_message_lower or "database" in error_message_lower:
            return "DB_CONNECTION_FAILED"
        elif "ollama" in error_message_lower or "llm" in error_message_lower:
            return "LLM_CONNECTION_FAILED"
        elif "qdrant" in error_message_lower:
            return "QDRANT_CONNECTION_FAILED"
    
    if "timeout" in error_message_lower:
        return "TASK_TIMEOUT"
    
    if "model" in error_message_lower and "not found" in error_message_lower:
        return "LLM_MODEL_NOT_FOUND"
    
    if "offline" in error_message_lower:
        return "TOOL_OFFLINE_MODE"
    
    if "worker" in error_message_lower and ("offline" in error_message_lower or "unavailable" in error_message_lower):
        return "WORKER_OFFLINE"
    
    return "UNKNOWN_ERROR"
