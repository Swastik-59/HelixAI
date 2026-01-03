"""
Example integration plugin: GitHub integration

Demonstrates how to create an integration plugin that connects to external services.
"""
from typing import Dict, Any, Optional
import httpx

from orchestrator.plugins.base import BasePlugin, PluginMetadata, PluginType


class GitHubIntegrationPlugin(BasePlugin):
    """
    GitHub API integration plugin.
    
    Provides GitHub repository and user information lookup.
    """
    
    def get_metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="github_integration",
            display_name="GitHub Integration",
            version="1.0.0",
            author="HelixAI Team",
            description="Fetch GitHub repository and user information",
            plugin_type=PluginType.TOOL,  # Changed to TOOL so it works with tool worker
            icon="🐙",
            config_schema={
                "type": "object",
                "properties": {
                    "token": {
                        "type": "string",
                        "description": "GitHub personal access token (optional, for higher rate limits)"
                    },
                    "base_url": {
                        "type": "string",
                        "default": "https://api.github.com",
                        "description": "GitHub API base URL"
                    }
                }
            }
        )
    
    async def on_load(self, config: Dict[str, Any]) -> None:
        """Initialize GitHub client"""
        await super().on_load(config)
        self.base_url = config.get("base_url", "https://api.github.com")
        self.token = config.get("token")
        self.headers = {
            "Accept": "application/vnd.github.v3+json"
        }
        if self.token:
            self.headers["Authorization"] = f"Bearer {self.token}"
        print(f"🐙 GitHub integration loaded")
    
    async def execute(self, query_type: str = "repo", **kwargs) -> Dict[str, Any]:
        """
        Execute GitHub query.
        
        Args:
            query_type: Type of query - "repo" or "user"
            **kwargs: Additional parameters (owner, repo, username, etc.)
            
        Returns:
            Query results
        """
        if query_type == "repo":
            owner = kwargs.get("owner")
            repo = kwargs.get("repo")
            if not owner or not repo:
                return {"status": "error", "error": "Both 'owner' and 'repo' parameters required"}
            return await self.get_repository(owner, repo)
        
        elif query_type == "user":
            username = kwargs.get("username")
            if not username:
                return {"status": "error", "error": "'username' parameter required"}
            return await self.get_user(username)
        
        else:
            return {"status": "error", "error": f"Unknown query_type: {query_type}. Use 'repo' or 'user'"}
    
    async def get_repository(self, owner: str, repo: str) -> Dict[str, Any]:
        """
        Get repository information.
        
        Args:
            owner: Repository owner
            repo: Repository name
            
        Returns:
            Repository data
        """
        try:
            url = f"{self.base_url}/repos/{owner}/{repo}"
            
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, headers=self.headers)
                response.raise_for_status()
                data = response.json()
            
            return {
                "status": "success",
                "name": data.get("name"),
                "full_name": data.get("full_name"),
                "description": data.get("description"),
                "stars": data.get("stargazers_count"),
                "forks": data.get("forks_count"),
                "language": data.get("language"),
                "url": data.get("html_url"),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
            }
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"status": "error", "error": "Repository not found"}
            return {"status": "error", "error": f"GitHub API error: {e.response.status_code}"}
        except Exception as e:
            return {"status": "error", "error": str(e)}
    
    async def get_user(self, username: str) -> Dict[str, Any]:
        """
        Get user information.
        
        Args:
            username: GitHub username
            
        Returns:
            User data
        """
        try:
            url = f"{self.base_url}/users/{username}"
            
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, headers=self.headers)
                response.raise_for_status()
                data = response.json()
            
            return {
                "status": "success",
                "login": data.get("login"),
                "name": data.get("name"),
                "bio": data.get("bio"),
                "public_repos": data.get("public_repos"),
                "followers": data.get("followers"),
                "following": data.get("following"),
                "url": data.get("html_url"),
                "created_at": data.get("created_at"),
            }
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {"status": "error", "error": "User not found"}
            return {"status": "error", "error": f"GitHub API error: {e.response.status_code}"}
        except Exception as e:
            return {"status": "error", "error": str(e)}
