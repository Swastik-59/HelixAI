# workers/tool_worker.py
import asyncio
import re
from datetime import datetime
from typing import Dict, Any
from workers.base.worker import BaseWorker
from workers.tools_worker.tools_registry import tool_registry

# Import plugin system
try:
    from orchestrator.plugins.registry import PluginRegistry
    from orchestrator.plugins.loader import PluginLoader
    from orchestrator.plugins.base import PluginType, PluginStatus
    PLUGINS_AVAILABLE = True
except ImportError:
    PLUGINS_AVAILABLE = False
    print("⚠️ Plugin system not available")


def extract_code_from_text(text: str) -> str:
    """
    Extract Python code from LLM output.
    Handles markdown code blocks and plain code.
    """
    if not text:
        return ""
    
    # Try to extract from markdown code blocks first
    # Match ```python ... ``` or ``` ... ```
    code_block_pattern = r'```(?:python)?\n?(.*?)```'
    matches = re.findall(code_block_pattern, text, re.DOTALL)
    if matches:
        return matches[0].strip()
    
    # If no code blocks, assume the entire text is code
    # Strip common non-code prefixes
    lines = text.strip().split('\n')
    code_lines = []
    for line in lines:
        # Skip lines that look like explanations
        if line.strip().startswith('#') or line.strip() == '':
            code_lines.append(line)
        elif any(line.strip().startswith(kw) for kw in ['def ', 'class ', 'import ', 'from ', 'if ', 'for ', 'while ', 'try:', 'with ', 'print(', 'return ']):
            code_lines.append(line)
        elif code_lines:  # Continue if we've started collecting code
            code_lines.append(line)
    
    return '\n'.join(code_lines).strip() if code_lines else text.strip()


class ToolWorker(BaseWorker):
    def __init__(self):
        super().__init__(worker_type="tool", capabilities=["tool"])
        self.registry = tool_registry
        self.plugin_registry = None
        self.plugin_tools = {}
        self._plugins_loaded = False
        print(f"🔧 Tool Worker initialized with {len(self.registry.list_tools())} built-in tools")
    
    async def _load_tool_plugins(self):
        """Load and register tool plugins"""
        try:
            self.plugin_registry = PluginRegistry()
            plugin_loader = PluginLoader()
            
            # Load all plugins from plugins/custom/
            results = await plugin_loader.load_all()
            print(f"🔍 Plugin load results: {results}")
            
            # Get all plugins (the registry is shared with orchestrator)
            all_plugins = list(self.plugin_registry.plugins.values())
            print(f"🔍 Total plugins in registry: {len(all_plugins)}")
            
            # Filter for TOOL type plugins that are enabled
            for plugin in all_plugins:
                metadata = plugin.get_metadata()
                print(f"🔍 Plugin: {metadata.name}, Type: {metadata.plugin_type}, Status: {plugin.status}")
                # Accept both TOOL and INTEGRATION types
                if metadata.plugin_type in (PluginType.TOOL, PluginType.INTEGRATION):
                    if plugin.status == PluginStatus.ENABLED:
                        self.plugin_tools[metadata.name] = plugin
                        print(f"🔌 Loaded tool plugin: {metadata.display_name} ({metadata.name})")
                    else:
                        print(f"⏸️ Plugin {metadata.name} not enabled, enabling now...")
                        await self.plugin_registry.enable(metadata.name)
                        self.plugin_tools[metadata.name] = plugin
                        print(f"✅ Enabled and loaded: {metadata.display_name}")
            
            if self.plugin_tools:
                print(f"✅ {len(self.plugin_tools)} tool plugin(s) loaded and ready")
            else:
                print("ℹ️ No tool plugins found")
            
            self._plugins_loaded = True
        except Exception as e:
            print(f"⚠️ Failed to load tool plugins: {e}")
            import traceback
            traceback.print_exc()
    
    async def start(self):
        """Override start to load plugins after event loop is running"""
        # Load plugins first if available
        if PLUGINS_AVAILABLE and not self._plugins_loaded:
            print("🔌 Loading tool plugins...")
            await self._load_tool_plugins()
        
        # Call parent start
        await super().start()
    
    def _calculate_tool_confidence(self, tool_name: str, result: Dict[str, Any]) -> float:
        """Calculate confidence score for tool execution result"""
        # Check for errors first
        if result.get("error"):
            return 0.1
        
        if tool_name == "web_search":
            results = result.get("results", [])
            if not results:
                return 0.2
            elif len(results) < 2:
                return 0.6
            else:
                return 0.9
        
        elif tool_name == "web_scraper":
            content = result.get("content", "")
            if not content or len(content) < 50:
                return 0.3
            elif len(content) < 200:
                return 0.6
            else:
                return 0.9
        
        elif tool_name == "code_executor":
            if not result.get("success"):
                return 0.1
            stdout = result.get("stdout", "") or result.get("output", "")
            if stdout:
                return 0.9
            return 0.7
        
        elif tool_name == "file_reader":
            content = result.get("content", "")
            if content:
                return 0.9
            return 0.3
        
        elif tool_name in ("shell_command", "shell"):
            if not result.get("success"):
                return 0.3
            stdout = result.get("stdout", "")
            if stdout:
                return 0.9
            return 0.7
        
        elif tool_name in ("file_writer", "file_editor"):
            if result.get("success"):
                return 0.9
            return 0.3
        
        elif tool_name == "file_list":
            if result.get("success"):
                return 0.9
            return 0.3
        
        elif tool_name == "file_info":
            if result.get("exists"):
                return 0.9
            return 0.3
        
        elif tool_name == "file_delete":
            if result.get("success"):
                return 0.9
            return 0.5  # Might just need confirmation
        
        # Default confidence for other tools
        return 0.8
    
    async def _execute_plugin_tool(self, tool_name: str, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a plugin tool"""
        try:
            plugin = self.plugin_tools[tool_name]
            
            # Extract tool parameters (same logic as built-in tools)
            if "args" in input_data and isinstance(input_data["args"], dict):
                tool_params = dict(input_data["args"])
            else:
                tool_params = {k: v for k, v in input_data.items() if k not in ["tool", "extract_code_from_parent", "description"]}
            
            print(f"🔌 Executing plugin tool '{tool_name}' with params: {list(tool_params.keys())}")
            
            # Execute plugin
            result = await plugin.execute(**tool_params)
            
            # Check if result has error
            if isinstance(result, dict) and result.get("status") == "error":
                print(f"❌ Plugin tool '{tool_name}' returned error: {result.get('error')}")
                return {
                    "status": "error",
                    "error": result.get("error", "Unknown plugin error"),
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "output_data": result,
                    "processed_at": datetime.utcnow().isoformat(),
                }
            
            # Success - calculate confidence
            confidence = 0.9 if result else 0.5
            
            print(f"✅ Plugin tool '{tool_name}' executed successfully")
            return {
                "status": "success",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": result,
                "tool_name": tool_name,
                "confidence": confidence,
                "is_plugin": True,
                "processed_at": datetime.utcnow().isoformat(),
            }
            
        except Exception as e:
            print(f"❌ Plugin tool '{tool_name}' execution failed: {e}")
            import traceback
            traceback.print_exc()
            return {
                "status": "error",
                "error": f"Plugin tool execution failed: {str(e)}",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": {},
                "processed_at": datetime.utcnow().isoformat(),
            }

    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute real tool based on tool name"""
        print("🔧 Executing Tool task...")
        
        input_data = task_data.get("input_data", {})
        tool_name = input_data.get("tool", "unknown")
        
        # Check if it's a plugin tool first
        if tool_name in self.plugin_tools:
            return await self._execute_plugin_tool(tool_name, input_data)
        
        # Get the built-in tool function
        tool_func = self.registry.get_tool(tool_name)
        
        if not tool_func:
            all_tools = self.registry.list_tools() + list(self.plugin_tools.keys())
            return {
                "status": "error",
                "error": f"Unknown tool: {tool_name}",
                "available_tools": all_tools,
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": {}
            }
        
        # Extract tool-specific parameters
        # Handle both formats:
        # 1. {"tool": "calc", "args": {"expression": "1+1"}}  <- from workflow builder
        # 2. {"tool": "calc", "expression": "1+1"}            <- direct format
        if "args" in input_data and isinstance(input_data["args"], dict):
            # Nested args format
            tool_params = dict(input_data["args"])
        else:
            # Direct format - remove non-param keys
            tool_params = {k: v for k, v in input_data.items() if k not in ["tool", "extract_code_from_parent", "description"]}
        
        # Special handling for code_executor: extract code from parent LLM output
        if tool_name == "code_executor" and input_data.get("extract_code_from_parent"):
            parent_outputs = input_data.get("parent_outputs", {})
            if parent_outputs:
                # Get the text from parent LLM output
                for parent_id, parent_data in parent_outputs.items():
                    if isinstance(parent_data, dict):
                        text = parent_data.get("text") or parent_data.get("content") or ""
                    else:
                        text = str(parent_data)
                    
                    if text:
                        extracted_code = extract_code_from_text(text)
                        if extracted_code:
                            tool_params["code"] = extracted_code
                            print(f"📝 Extracted {len(extracted_code)} chars of code from parent output")
                            break
        
        # Special handling for file_writer: extract content from parent LLM output
        if tool_name == "file_writer" and input_data.get("extract_content_from_parent"):
            parent_outputs = input_data.get("parent_outputs", {})
            use_parent_id = input_data.get("use_parent_id")
            if parent_outputs:
                # If specific parent ID requested, use that one
                if use_parent_id:
                    for parent_id, parent_data in parent_outputs.items():
                        # Match by step number suffix
                        if str(use_parent_id) in str(parent_id):
                            if isinstance(parent_data, dict):
                                text = parent_data.get("text") or parent_data.get("content") or ""
                            else:
                                text = str(parent_data)
                            if text:
                                content = extract_code_from_text(text) if text.strip().startswith("```") else text
                                tool_params["content"] = content
                                print(f"📝 Extracted {len(content)} chars from specific parent {parent_id[:8]}...")
                                break
                else:
                    # Use first available parent
                    for parent_id, parent_data in parent_outputs.items():
                        if isinstance(parent_data, dict):
                            text = parent_data.get("text") or parent_data.get("content") or ""
                        else:
                            text = str(parent_data)
                        
                        if text:
                            # For file content, we may need to extract from code blocks
                            content = extract_code_from_text(text) if text.strip().startswith("```") else text
                            tool_params["content"] = content
                            print(f"📝 Extracted {len(content)} chars of content for file_writer")
                            break
        
        # Special handling for shell_command: extract command from parent LLM output
        if tool_name in ("shell_command", "shell") and input_data.get("extract_command_from_parent"):
            parent_outputs = input_data.get("parent_outputs", {})
            if parent_outputs:
                for parent_id, parent_data in parent_outputs.items():
                    if isinstance(parent_data, dict):
                        text = parent_data.get("text") or parent_data.get("content") or ""
                    else:
                        text = str(parent_data)
                    
                    if text:
                        # Clean up command - remove code blocks if present
                        command = text.strip()
                        if command.startswith("```"):
                            lines = command.split("\n")
                            command = "\n".join(lines[1:-1]) if len(lines) > 2 else lines[1] if len(lines) > 1 else ""
                        command = command.strip()
                        tool_params["command"] = command
                        print(f"📝 Extracted command: {command[:50]}...")
                        break
        
        # Special handling for web_scraper: extract URL from parent output if not provided
        if tool_name == "web_scraper" and not tool_params.get("url"):
            parent_outputs = input_data.get("parent_outputs", {})
            if parent_outputs:
                import re
                url_pattern = r'https?://[^\s<>"{}|\\^`\[\]]+'
                for parent_id, parent_data in parent_outputs.items():
                    if isinstance(parent_data, dict):
                        text = parent_data.get("text") or parent_data.get("content") or ""
                    else:
                        text = str(parent_data)
                    
                    if text:
                        urls = re.findall(url_pattern, text)
                        if urls:
                            tool_params["url"] = urls[0]
                            print(f"📝 Extracted URL from parent: {urls[0]}")
                            break
        
        # Execute the tool (synchronously, but we're in async context)
        try:
            tool_result = await asyncio.to_thread(tool_func, **tool_params)
            
            # Check if tool returned an error
            if "error" in tool_result:
                print(f"⚠️  Tool '{tool_name}' returned error: {tool_result['error']}")
                return {
                    "status": "error",
                    "error": tool_result["error"],
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "output_data": tool_result,
                    "confidence": 0.0,
                    "processed_at": datetime.utcnow().isoformat(),
                }
            
            # Calculate confidence based on result quality
            confidence = self._calculate_tool_confidence(tool_name, tool_result)
            
            print(f"✅ Tool '{tool_name}' executed successfully (confidence: {confidence:.2f})")
            return {
                "status": "success",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": tool_result,
                "tool_name": tool_name,
                "confidence": confidence,
                "processed_at": datetime.utcnow().isoformat(),
            }
            
        except Exception as e:
            print(f"❌ Tool '{tool_name}' execution failed: {e}")
            return {
                "status": "error",
                "error": f"Tool execution failed: {str(e)}",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": {},
                "processed_at": datetime.utcnow().isoformat(),
            }


if __name__ == "__main__":
    asyncio.run(ToolWorker().start())
