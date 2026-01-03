"""
Health Check Endpoints for HelixAI

Provides comprehensive health status including:
- Database connectivity
- Redis connectivity
- Worker status
- System resources
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
import asyncio
import psutil
import os

from orchestrator.db.database import get_db
from orchestrator.messaging.redis_queue import redis_queue


router = APIRouter(tags=["health"])


async def check_database(db: AsyncSession) -> Dict[str, Any]:
    """Check database connectivity"""
    try:
        start = datetime.now()
        await db.execute(text("SELECT 1"))
        latency = (datetime.now() - start).total_seconds() * 1000
        return {
            "status": "healthy",
            "latency_ms": round(latency, 2),
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e),
        }


async def check_redis() -> Dict[str, Any]:
    """Check Redis connectivity"""
    try:
        if not redis_queue.redis_client:
            return {"status": "unhealthy", "error": "Not connected"}
        
        start = datetime.now()
        await redis_queue.redis_client.ping()
        latency = (datetime.now() - start).total_seconds() * 1000
        
        # Get queue stats
        streams = ["helixai:tasks", "helixai:llm", "helixai:tool", "helixai:rag", "helixai:dummy"]
        queue_lengths = {}
        for stream in streams:
            try:
                length = await redis_queue.redis_client.xlen(stream)
                queue_lengths[stream.replace("helixai:", "")] = length
            except:
                pass
        
        return {
            "status": "healthy",
            "latency_ms": round(latency, 2),
            "queues": queue_lengths,
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e),
        }


async def check_workers() -> Dict[str, Any]:
    """Check worker status from database using own session"""
    try:
        from orchestrator.db.models import Worker, WorkerStatus
        from orchestrator.db.database import AsyncSessionLocal
        from sqlalchemy import select
        
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Worker))
            workers = result.scalars().all()
            
            healthy_count = 0
            unhealthy_count = 0
            worker_list = []
            
            for w in workers:
                # Worker is healthy if not DEAD and has recent heartbeat
                is_healthy = w.status != WorkerStatus.DEAD
                
                # Check if heartbeat is recent (within 30 seconds)
                if w.last_heartbeat:
                    # Make both naive for comparison
                    last_hb = w.last_heartbeat.replace(tzinfo=None) if w.last_heartbeat.tzinfo else w.last_heartbeat
                    age = datetime.now() - last_hb
                    if age > timedelta(seconds=30):
                        is_healthy = False
                
                if is_healthy:
                    healthy_count += 1
                else:
                    unhealthy_count += 1
                
                worker_list.append({
                    "id": str(w.id)[:8],
                    "type": w.worker_type or "unknown",
                    "capabilities": w.capabilities or [],
                    "status": "healthy" if is_healthy else "unhealthy",
                })
            
            return {
                "status": "healthy" if unhealthy_count == 0 and healthy_count > 0 else "degraded" if healthy_count > 0 else "unhealthy",
                "total": len(workers),
                "healthy": healthy_count,
                "unhealthy": unhealthy_count,
                "workers": worker_list,
            }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e),
        }


def get_system_resources() -> Dict[str, Any]:
    """Get system resource usage"""
    try:
        # CPU
        cpu_percent = psutil.cpu_percent(interval=0.1)
        
        # Memory
        memory = psutil.virtual_memory()
        
        # Disk
        disk = psutil.disk_usage("/")
        
        return {
            "cpu_percent": cpu_percent,
            "memory": {
                "total_gb": round(memory.total / (1024**3), 2),
                "used_gb": round(memory.used / (1024**3), 2),
                "percent": memory.percent,
            },
            "disk": {
                "total_gb": round(disk.total / (1024**3), 2),
                "used_gb": round(disk.used / (1024**3), 2),
                "percent": round(disk.percent, 1),
            },
        }
    except Exception as e:
        return {"error": str(e)}


@router.get("/health")
async def health_check():
    """Basic health check - returns 200 if service is running"""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@router.get("/health/ready")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """
    Readiness check - verifies all dependencies are available.
    Use for Kubernetes readiness probe.
    """
    # Run checks in parallel
    db_check, redis_check = await asyncio.gather(
        check_database(db),
        check_redis(),
    )
    
    all_healthy = (
        db_check.get("status") == "healthy" and
        redis_check.get("status") == "healthy"
    )
    
    return {
        "status": "ready" if all_healthy else "not_ready",
        "timestamp": datetime.now().isoformat(),
        "checks": {
            "database": db_check,
            "redis": redis_check,
        }
    }


@router.get("/health/live")
async def liveness_check():
    """
    Liveness check - basic check that service is responsive.
    Use for Kubernetes liveness probe.
    """
    return {"status": "alive", "timestamp": datetime.now().isoformat()}


@router.get("/health/detailed")
async def detailed_health_check(db: AsyncSession = Depends(get_db)):
    """
    Detailed health check with all dependency status.
    Includes database, Redis, workers, and system resources.
    """
    # Run database and redis checks in parallel
    db_check, redis_check, worker_check = await asyncio.gather(
        check_database(db),
        check_redis(),
        check_workers(),
    )
    
    system = get_system_resources()
    
    # Determine overall status
    statuses = [
        db_check.get("status"),
        redis_check.get("status"),
        worker_check.get("status"),
    ]
    
    if all(s == "healthy" for s in statuses):
        overall = "healthy"
    elif any(s == "unhealthy" for s in statuses):
        overall = "unhealthy"
    else:
        overall = "degraded"
    
    return {
        "status": overall,
        "timestamp": datetime.now().isoformat(),
        "version": os.getenv("APP_VERSION", "0.1.0"),
        "uptime_seconds": get_uptime(),
        "checks": {
            "database": db_check,
            "redis": redis_check,
            "workers": worker_check,
        },
        "system": system,
    }


@router.get("/health/models")
async def get_model_config():
    """
    Get current multi-model LLM configuration.
    Shows all configured models and role mappings.
    """
    provider = os.getenv("LLM_PROVIDER", "ollama")
    default_model = os.getenv("LLM_MODEL", "llama3")

    models = {
        "default": default_model,
        "1": os.getenv("LLM_MODEL_1", default_model),
        "2": os.getenv("LLM_MODEL_2", default_model),
        "3": os.getenv("LLM_MODEL_3", default_model),
        "4": os.getenv("LLM_MODEL_4", default_model),
        "5": os.getenv("LLM_MODEL_5", default_model),
    }

    model_names = {
        "default": os.getenv("LLM_MODEL_NAME", default_model),
        "1": os.getenv("LLM_MODEL_1_NAME", models["1"]),
        "2": os.getenv("LLM_MODEL_2_NAME", models["2"]),
        "3": os.getenv("LLM_MODEL_3_NAME", models["3"]),
        "4": os.getenv("LLM_MODEL_4_NAME", models["4"]),
        "5": os.getenv("LLM_MODEL_5_NAME", models["5"]),
    }

    role_slots = {
        "planner": os.getenv("LLM_MODEL_PLANNER", "default"),
        "coder": os.getenv("LLM_MODEL_CODER", "default"),
        "analyst": os.getenv("LLM_MODEL_ANALYST", "default"),
        "writer": os.getenv("LLM_MODEL_WRITER", "default"),
        "researcher": os.getenv("LLM_MODEL_RESEARCHER", "default"),
        "default": os.getenv("LLM_MODEL_DEFAULT_ROLE", "default"),
    }

    # Resolve role slots to actual model strings
    role_assignments = {
        role: models.get(slot, default_model)
        for role, slot in role_slots.items()
    }

    # Consider multi-model enabled if at least one slot differs from default
    # or if multiple unique models are configured.
    unique_models = {m for m in models.values() if m}
    multi_model_enabled = len(unique_models) > 1

    configured_models = {k: v for k, v in models.items() if k != "default" and v}

    return {
        # New (UI-friendly) shape
        "multi_model_enabled": multi_model_enabled,
        "default_model": default_model,
        "configured_models": configured_models,
        "model_names": model_names,
        "role_assignments": role_assignments,
        "role_slots": role_slots,
        "provider": provider,

        # Backward-compatible fields (older UI/clients)
        "models": models,
        "role_mappings": role_slots,
        "help": {
            "description": "Configure models in .env file",
            "example": {
                "LLM_MODEL": "llama3",
                "LLM_MODEL_1": "mistral",
                "LLM_MODEL_2": "qwen2.5",
                "LLM_MODEL_3": "codellama",
                "LLM_MODEL_CODER": "3",
            },
        },
    }


@router.get("/health/offline")
async def get_offline_status():
    """
    Get current offline mode status with auto-detection.
    Shows what features are available based on network connectivity.
    """
    # Import network status for auto-detection
    try:
        from config.settings import network_status
        status = network_status.get_status()
        is_offline = status["is_offline"]
        auto_detected = status["auto_detected"]
        last_check = status["last_check"]
        force_offline = status["force_offline"]
    except ImportError:
        # Fallback
        is_offline = os.getenv("OFFLINE_MODE", "false").lower() == "true"
        auto_detected = False
        last_check = None
        force_offline = is_offline
    
    return {
        "offline_mode": is_offline,
        "auto_detected": auto_detected,
        "force_offline": force_offline,
        "last_network_check": last_check,
        "features": {
            "llm_chat": {"available": True, "note": "Fully local with Ollama"},
            "rag_documents": {"available": True, "note": "Local embeddings & vector store"},
            "code_executor": {"available": True, "note": "Local Python execution"},
            "file_reader": {"available": True, "note": "Local file access"},
            "web_search": {"available": not is_offline, "note": "Network unavailable" if is_offline else "DuckDuckGo"},
            "web_scraper": {"available": not is_offline, "note": "Network unavailable" if is_offline else "HTTP requests"},
            "reddit_search": {"available": not is_offline, "note": "Network unavailable" if is_offline else "Via DuckDuckGo"},
        },
        "how_to_force_offline": "Set OFFLINE_MODE=true in .env file",
        "auto_detection": "Network connectivity is checked automatically every 60 seconds",
    }


# Track startup time
_startup_time = datetime.now()

def get_uptime() -> int:
    """Get service uptime in seconds"""
    return int((datetime.now() - _startup_time).total_seconds())
