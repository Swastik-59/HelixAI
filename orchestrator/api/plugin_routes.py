"""
Plugin management API routes
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from orchestrator.plugins.registry import plugin_registry
from orchestrator.plugins.loader import plugin_loader
from orchestrator.plugins.base import PluginType, PluginStatus

router = APIRouter(prefix="/api/v1/plugins", tags=["plugins"])


class PluginConfigUpdate(BaseModel):
    """Plugin configuration update request"""
    config: Dict[str, Any]


class PluginActionRequest(BaseModel):
    """Plugin action request (enable/disable/reload)"""
    action: str  # "enable", "disable", "reload"
    config: Optional[Dict[str, Any]] = None


@router.get("")
async def list_plugins():
    """
    List all registered plugins with metadata and status.
    
    Returns:
        - plugins: List of plugin info
        - count: Total number of plugins
        - enabled_count: Number of enabled plugins
    """
    plugins = plugin_registry.list_all()
    enabled_count = len([p for p in plugins if p["status"]["status"] == PluginStatus.ENABLED])
    
    return {
        "plugins": plugins,
        "count": len(plugins),
        "enabled_count": enabled_count,
    }


@router.get("/{plugin_name}")
async def get_plugin(plugin_name: str):
    """
    Get detailed information about a specific plugin.
    
    Args:
        plugin_name: Plugin identifier
        
    Returns:
        - metadata: Plugin metadata
        - status: Plugin status and health
        - config: Current configuration
        - readme: Plugin documentation (if available)
    """
    plugin = plugin_registry.get(plugin_name)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_name}' not found")
    
    metadata = plugin.get_metadata()
    readme = plugin_loader.get_plugin_readme(plugin_name)
    
    return {
        "metadata": metadata.dict(),
        "status": plugin.get_status_info(),
        "config": plugin.config,
        "readme": readme or "No documentation available.",
    }


@router.post("/{plugin_name}/action")
async def plugin_action(plugin_name: str, request: PluginActionRequest):
    """
    Perform an action on a plugin (enable, disable, reload).
    
    Args:
        plugin_name: Plugin identifier
        request: Action and optional config
        
    Returns:
        - success: Whether action succeeded
        - message: Result message
        - status: New plugin status
    """
    plugin = plugin_registry.get(plugin_name)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_name}' not found")
    
    try:
        if request.action == "enable":
            await plugin_registry.enable(plugin_name)
            message = f"Plugin '{plugin_name}' enabled"
        
        elif request.action == "disable":
            await plugin_registry.disable(plugin_name)
            message = f"Plugin '{plugin_name}' disabled"
        
        elif request.action == "reload":
            await plugin_registry.reload(plugin_name, request.config)
            message = f"Plugin '{plugin_name}' reloaded"
        
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown action '{request.action}'. Use: enable, disable, reload"
            )
        
        return {
            "success": True,
            "message": message,
            "status": plugin.get_status_info(),
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{plugin_name}/config")
async def update_plugin_config(plugin_name: str, request: PluginConfigUpdate):
    """
    Update plugin configuration.
    
    Args:
        plugin_name: Plugin identifier
        request: New configuration
        
    Returns:
        - success: Whether update succeeded
        - config: Updated configuration
    """
    plugin = plugin_registry.get(plugin_name)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_name}' not found")
    
    try:
        await plugin_registry.update_config(plugin_name, request.config)
        
        return {
            "success": True,
            "config": plugin.config,
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/discover")
async def discover_plugins():
    """
    Scan for new plugins in the plugins directory.
    
    Returns:
        - discovered: Number of plugins found
        - loaded: Number successfully loaded
        - errors: Any loading errors
    """
    try:
        # Get plugin config from settings if available
        plugin_config = getattr(settings, 'plugin_config', {})
        
        results = await plugin_loader.load_all(plugin_config)
        
        loaded = [name for name, status in results.items() if status == "loaded"]
        errors = {name: status for name, status in results.items() if status != "loaded"}
        
        return {
            "discovered": len(results),
            "loaded": len(loaded),
            "loaded_plugins": loaded,
            "errors": errors,
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/types/{plugin_type}")
async def get_plugins_by_type(plugin_type: str):
    """
    Get all plugins of a specific type.
    
    Args:
        plugin_type: Plugin type (worker, tool, llm_provider, etc.)
        
    Returns:
        - plugins: List of plugins of this type
        - count: Number of plugins
    """
    try:
        ptype = PluginType(plugin_type)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid plugin type. Valid types: {[t.value for t in PluginType]}"
        )
    
    plugins = plugin_registry.get_by_type(ptype)
    
    return {
        "plugins": [
            {
                "metadata": p.get_metadata().dict(),
                "status": p.get_status_info(),
            }
            for p in plugins
        ],
        "count": len(plugins),
    }
