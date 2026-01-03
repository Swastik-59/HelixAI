from pydantic_settings import BaseSettings
from pydantic import Field
import socket
import asyncio
import os
from typing import Optional
from datetime import datetime


def check_internet_sync(timeout: float = 3.0) -> bool:
    """
    Synchronously check if internet is available.
    Tries multiple reliable hosts to avoid false negatives.
    """
    hosts = [
        ("8.8.8.8", 53),        # Google DNS
        ("1.1.1.1", 53),        # Cloudflare DNS
        ("208.67.222.222", 53), # OpenDNS
    ]
    
    for host, port in hosts:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect((host, port))
            sock.close()
            return True
        except (socket.timeout, socket.error, OSError):
            continue
    
    return False


async def check_internet_async(timeout: float = 3.0) -> bool:
    """Async version of internet check"""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: check_internet_sync(timeout))


class NetworkStatus:
    """Tracks network connectivity status with auto-detection"""
    
    def __init__(self):
        self._is_online: Optional[bool] = None
        self._last_check: Optional[datetime] = None
        self._check_interval = 60  # seconds between checks
        self._force_offline = os.getenv("OFFLINE_MODE", "false").lower() == "true"
    
    @property
    def is_offline(self) -> bool:
        """Returns True if offline (forced or detected)"""
        if self._force_offline:
            return True
        
        # Check if we need to refresh status
        if self._is_online is None or self._should_recheck():
            self._is_online = check_internet_sync(timeout=2.0)
            self._last_check = datetime.now()
            
            if not self._is_online:
                print("📴 Network offline detected - enabling offline mode")
            else:
                print("🌐 Network online")
        
        return not self._is_online
    
    @property
    def is_online(self) -> bool:
        """Returns True if online"""
        return not self.is_offline
    
    def _should_recheck(self) -> bool:
        """Check if we should re-test connectivity"""
        if self._last_check is None:
            return True
        elapsed = (datetime.now() - self._last_check).total_seconds()
        return elapsed > self._check_interval
    
    async def check_async(self) -> bool:
        """Async check - useful for background monitoring"""
        if self._force_offline:
            return False
        
        self._is_online = await check_internet_async(timeout=2.0)
        self._last_check = datetime.now()
        return self._is_online
    
    def force_offline(self, value: bool = True):
        """Manually force offline mode"""
        self._force_offline = value
        if value:
            print("🔒 Offline mode forced ON")
        else:
            print("🔓 Offline mode forced OFF - will auto-detect")
    
    def get_status(self) -> dict:
        """Get current network status as dict"""
        return {
            "is_online": self.is_online,
            "is_offline": self.is_offline,
            "force_offline": self._force_offline,
            "last_check": self._last_check.isoformat() if self._last_check else None,
            "auto_detected": not self._force_offline,
        }


# Global network status instance
network_status = NetworkStatus()


class Settings(BaseSettings):
    # Database
    database_url: str = Field(
        alias="DATABASE_URL",
        default="postgresql+asyncpg://helixai:helixai_pass@localhost:5432/helixai_db",
    )

    # Redis
    redis_url: str = Field(alias="REDIS_URL", default="redis://localhost:6379/0")

    # API
    api_host: str = Field(alias="API_HOST", default="0.0.0.0")
    api_port: int = Field(alias="API_PORT", default=8000)

    # Data persistence
    data_dir: str = Field(
        alias="HELIXAI_DATA_DIR",
        default=os.path.expanduser("~/.helixai/data"),
    )

    # Worker
    worker_poll_interval: int = Field(alias="WORKER_POLL_INTERVAL", default=1)
    task_timeout: int = Field(alias="TASK_TIMEOUT", default=300)

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "allow"  # Allow extra env vars like LLM_MODEL, LLM_PROVIDER


settings = Settings()
