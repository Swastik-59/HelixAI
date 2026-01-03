"""
Plugin loader - discovers and loads plugins from filesystem
"""
import os
import sys
import importlib
import importlib.util
from pathlib import Path
from typing import List, Dict, Any, Type
import inspect

from orchestrator.plugins.base import BasePlugin, PluginMetadata
from orchestrator.plugins.registry import plugin_registry
from config.settings import settings


class PluginLoader:
    """
    Discovers and loads plugins from the plugins directory.
    
    Plugins can be:
    1. Python files in plugins/custom/ directory
    2. Python packages in plugins/custom/ directory
    3. Installed pip packages with helixai_plugin_ prefix
    
    Example structure:
        plugins/
            custom/
                my_tool.py           # Single-file plugin
                my_worker/           # Package plugin
                    __init__.py
                    worker.py
    """
    
    def __init__(self, plugins_dir: Path = None):
        """
        Initialize plugin loader.
        
        Args:
            plugins_dir: Custom plugins directory (default: PROJECT_ROOT/plugins/custom)
        """
        if plugins_dir is None:
            project_root = Path(__file__).parent.parent.parent
            plugins_dir = project_root / "plugins" / "custom"
        
        self.plugins_dir = plugins_dir
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        
        # Add plugins dir to Python path
        plugins_parent = str(self.plugins_dir.parent)
        if plugins_parent not in sys.path:
            sys.path.insert(0, plugins_parent)
    
    def discover_plugins(self) -> List[Type[BasePlugin]]:
        """
        Discover all plugin classes in the plugins directory.
        
        Returns:
            List of plugin classes (not instances)
        """
        discovered = []
        
        # Scan custom plugins directory
        if self.plugins_dir.exists():
            for item in self.plugins_dir.iterdir():
                if item.name.startswith('_') or item.name.startswith('.'):
                    continue
                
                if item.is_file() and item.suffix == '.py':
                    # Single file plugin
                    plugins = self._load_from_file(item)
                    discovered.extend(plugins)
                
                elif item.is_dir() and (item / '__init__.py').exists():
                    # Package plugin
                    plugins = self._load_from_package(item)
                    discovered.extend(plugins)
        
        # Scan for installed pip plugins (helixai_plugin_*)
        # discovered.extend(self._discover_installed_plugins())
        
        return discovered
    
    def _load_from_file(self, file_path: Path) -> List[Type[BasePlugin]]:
        """Load plugin classes from a Python file"""
        try:
            module_name = f"custom.{file_path.stem}"
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            if spec is None or spec.loader is None:
                return []
            
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            
            return self._extract_plugin_classes(module)
            
        except Exception as e:
            print(f"⚠️ Failed to load plugin from {file_path}: {e}")
            return []
    
    def _load_from_package(self, package_dir: Path) -> List[Type[BasePlugin]]:
        """Load plugin classes from a package directory"""
        try:
            module_name = f"custom.{package_dir.name}"
            module = importlib.import_module(module_name)
            return self._extract_plugin_classes(module)
            
        except Exception as e:
            print(f"⚠️ Failed to load plugin package {package_dir.name}: {e}")
            return []
    
    def _extract_plugin_classes(self, module) -> List[Type[BasePlugin]]:
        """Extract all BasePlugin subclasses from a module"""
        plugins = []
        
        for name, obj in inspect.getmembers(module, inspect.isclass):
            # Skip the base class itself
            if obj is BasePlugin:
                continue
            
            # Check if it's a plugin subclass
            if issubclass(obj, BasePlugin) and hasattr(obj, 'get_metadata'):
                plugins.append(obj)
        
        return plugins
    
    async def load_all(self, config: Dict[str, Dict[str, Any]] = None) -> Dict[str, str]:
        """
        Discover and load all plugins.
        
        Args:
            config: Plugin configurations keyed by plugin name
                   Example: {"my_tool": {"api_key": "..."}}
        
        Returns:
            Dict of plugin_name -> status ("loaded", "error")
        """
        plugin_classes = self.discover_plugins()
        results = {}
        
        for plugin_class in plugin_classes:
            try:
                # Instantiate plugin
                plugin = plugin_class()
                metadata = plugin.get_metadata()
                
                # Get config for this plugin
                plugin_config = (config or {}).get(metadata.name, {})
                
                # Register with registry
                await plugin_registry.register(plugin, plugin_config)
                results[metadata.name] = "loaded"
                
            except Exception as e:
                print(f"❌ Failed to load plugin {plugin_class.__name__}: {e}")
                results[plugin_class.__name__] = f"error: {str(e)}"
        
        return results
    
    async def load_plugin(self, plugin_class: Type[BasePlugin], config: Dict = None) -> None:
        """
        Load a specific plugin class.
        
        Args:
            plugin_class: Plugin class to instantiate and load
            config: Plugin configuration
        """
        plugin = plugin_class()
        await plugin_registry.register(plugin, config or {})
    
    def get_plugin_readme(self, plugin_name: str) -> str:
        """
        Get README content for a plugin if available.
        
        Args:
            plugin_name: Name of plugin
            
        Returns:
            README content or empty string
        """
        readme_path = self.plugins_dir / plugin_name / "README.md"
        if readme_path.exists():
            return readme_path.read_text()
        return ""


# Global loader instance
plugin_loader = PluginLoader()
