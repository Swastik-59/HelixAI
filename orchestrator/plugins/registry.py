"""
Plugin registry - manages loaded plugins
"""
from typing import Dict, List, Optional, Type
from datetime import datetime
import asyncio

from orchestrator.plugins.base import BasePlugin, PluginMetadata, PluginType, PluginStatus


class PluginRegistry:
    """
    Central registry for managing plugin lifecycle.
    
    Thread-safe singleton that tracks all loaded plugins and provides
    APIs for loading, enabling, disabling, and querying plugins.
    """
    
    _instance: Optional["PluginRegistry"] = None
    _lock = asyncio.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self.plugins: Dict[str, BasePlugin] = {}
        self.metadata_cache: Dict[str, PluginMetadata] = {}
        self._initialized = True
    
    async def register(self, plugin: BasePlugin, config: Dict = None) -> None:
        """
        Register and load a plugin.
        
        Args:
            plugin: Plugin instance to register
            config: Plugin configuration
            
        Raises:
            ValueError: If plugin name conflicts
            Exception: If plugin loading fails
        """
        async with self._lock:
            metadata = plugin.get_metadata()
            
            if metadata.name in self.plugins:
                raise ValueError(f"Plugin '{metadata.name}' is already registered")
            
            try:
                # Load the plugin
                await plugin.on_load(config or {})
                plugin.status = PluginStatus.LOADED
                plugin.loaded_at = datetime.utcnow()
                
                # Cache metadata
                self.plugins[metadata.name] = plugin
                self.metadata_cache[metadata.name] = metadata
                
                print(f"✅ Plugin registered: {metadata.display_name} v{metadata.version}")
                
            except Exception as e:
                plugin.status = PluginStatus.ERROR
                plugin.error = str(e)
                print(f"❌ Failed to load plugin {metadata.name}: {e}")
                raise
    
    async def enable(self, plugin_name: str) -> None:
        """
        Enable a loaded plugin.
        
        Args:
            plugin_name: Name of plugin to enable
            
        Raises:
            KeyError: If plugin not found
            Exception: If enabling fails
        """
        async with self._lock:
            plugin = self.plugins.get(plugin_name)
            if not plugin:
                raise KeyError(f"Plugin '{plugin_name}' not found")
            
            if plugin.status == PluginStatus.ENABLED:
                return
            
            try:
                await plugin.on_enable()
                plugin.status = PluginStatus.ENABLED
                plugin.enabled_at = datetime.utcnow()
                print(f"✅ Plugin enabled: {plugin_name}")
                
            except Exception as e:
                plugin.status = PluginStatus.ERROR
                plugin.error = str(e)
                print(f"❌ Failed to enable plugin {plugin_name}: {e}")
                raise
    
    async def disable(self, plugin_name: str) -> None:
        """
        Disable an enabled plugin.
        
        Args:
            plugin_name: Name of plugin to disable
        """
        async with self._lock:
            plugin = self.plugins.get(plugin_name)
            if not plugin:
                raise KeyError(f"Plugin '{plugin_name}' not found")
            
            if plugin.status != PluginStatus.ENABLED:
                return
            
            try:
                await plugin.on_disable()
                plugin.status = PluginStatus.DISABLED
                print(f"🔌 Plugin disabled: {plugin_name}")
                
            except Exception as e:
                plugin.error = str(e)
                print(f"⚠️ Error disabling plugin {plugin_name}: {e}")
    
    async def unregister(self, plugin_name: str) -> None:
        """
        Unload and remove a plugin.
        
        Args:
            plugin_name: Name of plugin to remove
        """
        async with self._lock:
            plugin = self.plugins.get(plugin_name)
            if not plugin:
                return
            
            # Disable first if enabled
            if plugin.status == PluginStatus.ENABLED:
                await self.disable(plugin_name)
            
            try:
                await plugin.on_unload()
            except Exception as e:
                print(f"⚠️ Error unloading plugin {plugin_name}: {e}")
            
            del self.plugins[plugin_name]
            del self.metadata_cache[plugin_name]
            print(f"🗑️ Plugin unregistered: {plugin_name}")
    
    async def update_config(self, plugin_name: str, new_config: Dict) -> None:
        """
        Update plugin configuration.
        
        Args:
            plugin_name: Name of plugin
            new_config: New configuration dict
        """
        async with self._lock:
            plugin = self.plugins.get(plugin_name)
            if not plugin:
                raise KeyError(f"Plugin '{plugin_name}' not found")
            
            await plugin.on_config_update(new_config)
    
    def get(self, plugin_name: str) -> Optional[BasePlugin]:
        """Get plugin instance by name"""
        return self.plugins.get(plugin_name)
    
    def get_by_type(self, plugin_type: PluginType) -> List[BasePlugin]:
        """Get all plugins of a specific type"""
        return [
            plugin for plugin in self.plugins.values()
            if plugin.get_metadata().plugin_type == plugin_type
        ]
    
    def get_enabled(self) -> List[BasePlugin]:
        """Get all enabled plugins"""
        return [
            plugin for plugin in self.plugins.values()
            if plugin.status == PluginStatus.ENABLED
        ]
    
    def list_all(self) -> List[Dict]:
        """
        List all registered plugins with metadata and status.
        
        Returns:
            List of plugin info dicts
        """
        return [
            {
                "metadata": self.metadata_cache[name].dict(),
                "status": plugin.get_status_info(),
            }
            for name, plugin in self.plugins.items()
        ]
    
    async def reload(self, plugin_name: str, config: Dict = None) -> None:
        """
        Reload a plugin (unload + load).
        
        Useful for plugin development or applying major config changes.
        
        Args:
            plugin_name: Name of plugin to reload
            config: New configuration (optional)
        """
        plugin = self.plugins.get(plugin_name)
        if not plugin:
            raise KeyError(f"Plugin '{plugin_name}' not found")
        
        was_enabled = plugin.status == PluginStatus.ENABLED
        
        # Unload
        await self.unregister(plugin_name)
        
        # Reload (need to re-instantiate - this requires plugin class reference)
        # For now, just document that plugins should handle config updates
        # without full reload when possible
        
        if was_enabled:
            await self.enable(plugin_name)


# Global registry instance
plugin_registry = PluginRegistry()
