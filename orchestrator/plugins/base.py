"""
Base plugin interface and types
"""
from abc import ABC, abstractmethod
from enum import Enum
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from datetime import datetime


class PluginType(str, Enum):
    """Plugin types supported by the system"""
    WORKER = "worker"           # Custom worker implementation
    TOOL = "tool"               # Custom tool for tool worker
    LLM_PROVIDER = "llm_provider"  # Custom LLM provider
    MIDDLEWARE = "middleware"   # Request/response middleware
    INTEGRATION = "integration" # External service integration


class PluginStatus(str, Enum):
    """Plugin lifecycle states"""
    UNLOADED = "unloaded"
    LOADED = "loaded"
    ENABLED = "enabled"
    DISABLED = "disabled"
    ERROR = "error"


class PluginMetadata(BaseModel):
    """Plugin metadata and configuration"""
    name: str = Field(..., description="Unique plugin identifier")
    display_name: str = Field(..., description="Human-readable name")
    version: str = Field(..., description="Semantic version (e.g., 1.0.0)")
    author: str = Field(..., description="Plugin author")
    description: str = Field(..., description="What the plugin does")
    plugin_type: PluginType = Field(..., description="Type of plugin")
    dependencies: List[str] = Field(default_factory=list, description="Required Python packages")
    config_schema: Dict[str, Any] = Field(default_factory=dict, description="JSON schema for plugin config")
    homepage: Optional[str] = Field(None, description="Plugin documentation URL")
    icon: Optional[str] = Field(None, description="Emoji or icon identifier")
    
    class Config:
        use_enum_values = True


class BasePlugin(ABC):
    """
    Base class for all HelixAI plugins.
    
    Plugins extend the system with custom functionality without modifying core code.
    Each plugin has a lifecycle: load → enable → disable → unload
    
    Example:
        class MyToolPlugin(BasePlugin):
            def get_metadata(self) -> PluginMetadata:
                return PluginMetadata(
                    name="my_tool",
                    display_name="My Custom Tool",
                    version="1.0.0",
                    author="Your Name",
                    description="Does something useful",
                    plugin_type=PluginType.TOOL
                )
            
            async def on_load(self, config: Dict[str, Any]) -> None:
                self.api_key = config.get("api_key")
            
            async def on_enable(self) -> None:
                print("Tool enabled!")
            
            async def execute(self, **kwargs) -> Dict[str, Any]:
                # Your custom logic
                return {"status": "success", "result": "data"}
    """
    
    def __init__(self):
        self.status = PluginStatus.UNLOADED
        self.config: Dict[str, Any] = {}
        self.error: Optional[str] = None
        self.loaded_at: Optional[datetime] = None
        self.enabled_at: Optional[datetime] = None
    
    @abstractmethod
    def get_metadata(self) -> PluginMetadata:
        """
        Return plugin metadata.
        
        Must be implemented by all plugins to provide identification and configuration.
        """
        pass
    
    async def on_load(self, config: Dict[str, Any]) -> None:
        """
        Called when plugin is loaded into memory.
        
        Use this to:
        - Validate configuration
        - Initialize resources (don't connect yet)
        - Set up internal state
        
        Args:
            config: Plugin-specific configuration from settings
            
        Raises:
            Exception: If loading fails (plugin won't be registered)
        """
        self.config = config
    
    async def on_enable(self) -> None:
        """
        Called when plugin is enabled for use.
        
        Use this to:
        - Establish connections to external services
        - Start background tasks
        - Register event handlers
        
        Raises:
            Exception: If enabling fails (plugin state → ERROR)
        """
        pass
    
    async def on_disable(self) -> None:
        """
        Called when plugin is disabled.
        
        Use this to:
        - Close connections
        - Stop background tasks
        - Clean up resources (but keep state for re-enable)
        """
        pass
    
    async def on_unload(self) -> None:
        """
        Called when plugin is being removed from memory.
        
        Use this to:
        - Final cleanup
        - Persist any state if needed
        - Release all resources
        """
        pass
    
    async def on_config_update(self, new_config: Dict[str, Any]) -> None:
        """
        Called when plugin configuration changes.
        
        Args:
            new_config: Updated configuration
        """
        self.config = new_config
    
    def get_status_info(self) -> Dict[str, Any]:
        """
        Get current plugin status and health information.
        
        Override to provide custom health metrics.
        """
        return {
            "status": self.status,
            "error": self.error,
            "loaded_at": self.loaded_at.isoformat() if self.loaded_at else None,
            "enabled_at": self.enabled_at.isoformat() if self.enabled_at else None,
            "config_keys": list(self.config.keys()),
        }
