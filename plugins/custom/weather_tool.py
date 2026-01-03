"""
Example tool plugin: Weather lookup

This plugin demonstrates how to create a custom tool that can be used
by the tool worker to fetch weather information.
"""
from typing import Dict, Any
import httpx

from orchestrator.plugins.base import BasePlugin, PluginMetadata, PluginType


class WeatherToolPlugin(BasePlugin):
    """
    Weather lookup tool plugin.
    
    Fetches weather data from wttr.in service.
    """
    
    def get_metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="weather_tool",
            display_name="Weather Lookup",
            version="1.0.0",
            author="HelixAI Team",
            description="Get current weather and forecast for any location",
            plugin_type=PluginType.TOOL,
            icon="🌤️",
            config_schema={
                "type": "object",
                "properties": {
                    "format": {
                        "type": "string",
                        "enum": ["text", "json"],
                        "default": "json",
                        "description": "Response format"
                    },
                    "units": {
                        "type": "string",
                        "enum": ["metric", "imperial"],
                        "default": "metric",
                        "description": "Temperature units"
                    }
                }
            }
        )
    
    async def on_load(self, config: Dict[str, Any]) -> None:
        """Initialize the weather tool"""
        await super().on_load(config)
        self.format = config.get("format", "json")
        self.units = "m" if config.get("units", "metric") == "metric" else "u"
        print(f"🌤️ Weather tool loaded (format={self.format}, units={self.units})")
    
    async def execute(self, location: str = None, **kwargs) -> Dict[str, Any]:
        """
        Fetch weather for a location.
        
        Args:
            location: City name or coordinates
            
        Returns:
            Weather data dict
        """
        if not location:
            return {
                "status": "error",
                "error": "Location parameter required"
            }
        
        try:
            url = f"https://wttr.in/{location}?format=j1&{self.units}"
            
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                response.raise_for_status()
                data = response.json()
            
            # Extract key weather info
            current = data.get("current_condition", [{}])[0]
            
            return {
                "status": "success",
                "location": location,
                "temperature": current.get("temp_C" if self.units == "m" else "temp_F"),
                "description": current.get("weatherDesc", [{}])[0].get("value", "Unknown"),
                "humidity": current.get("humidity"),
                "wind_speed": current.get("windspeedKmph" if self.units == "m" else "windspeedMiles"),
                "feels_like": current.get("FeelsLikeC" if self.units == "m" else "FeelsLikeF"),
                "raw_data": data if self.format == "json" else None,
            }
            
        except httpx.HTTPError as e:
            return {
                "status": "error",
                "error": f"Failed to fetch weather: {str(e)}"
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e)
            }
