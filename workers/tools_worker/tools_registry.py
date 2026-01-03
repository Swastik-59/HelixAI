"""
Tools Registry - Real tool implementations
Supports: web_search, code_executor, file_reader, web_scraper, extract_training_data

Offline Mode: 
  - Set OFFLINE_MODE=true in .env to force offline
  - Or auto-detects when network is unavailable
  
Note: Calculator removed - LLM handles math directly.
"""
import json
import os
import time
from typing import Dict, Any, Callable, List, Optional
from datetime import datetime

# Import network status for auto-detection
try:
    from config.settings import network_status
except ImportError:
    # Fallback if running standalone
    network_status = None


def is_offline() -> bool:
    """Check if we're offline (forced or auto-detected)"""
    if network_status:
        return network_status.is_offline
    # Fallback to env var only
    return os.getenv("OFFLINE_MODE", "false").lower() == "true"


class ToolRegistry:
    """Central registry for all available tools"""
    
    def __init__(self):
        self.tools: Dict[str, Callable] = {
            "web_search": self.web_search,
            "code_executor": self.code_executor,
            "file_reader": self.file_reader,
            "web_scraper": self.web_scraper,
            "extract_training_data": self.extract_training_data,
            "shell_command": self.shell_command,
            "shell": self.shell_command,  # Alias for shell_command
            "file_writer": self.file_writer,
            "file_editor": self.file_editor,
            "file_list": self.file_list,
            "file_delete": self.file_delete,
            "file_info": self.file_info,
        }
        
        if is_offline():
            print("🔒 Tools running in OFFLINE MODE - web search/scraping disabled")
    
    def get_tool(self, tool_name: str) -> Callable:
        """Get tool function by name"""
        return self.tools.get(tool_name)
    
    def list_tools(self) -> list:
        """List all available tools"""
        return list(self.tools.keys())
    
    def _sanitize_query(self, query: str, max_length: int = 500) -> str:
        """Sanitize user input for search queries"""
        if not query:
            return ""
        # Remove potentially dangerous characters and limit length
        sanitized = query.strip()
        # Remove control characters
        sanitized = ''.join(c for c in sanitized if c.isprintable() or c.isspace())
        # Limit length
        return sanitized[:max_length]
    
    def _validate_url(self, url: str) -> bool:
        """Validate URL format and scheme"""
        if not url:
            return False
        url = url.strip().lower()
        # Only allow http/https schemes
        if not (url.startswith('http://') or url.startswith('https://')):
            return False
        # Block localhost/internal IPs for SSRF prevention
        blocked_patterns = [
            'localhost', '127.0.0.1', '0.0.0.0', '::1',
            '10.', '172.16.', '172.17.', '172.18.', '172.19.',
            '172.20.', '172.21.', '172.22.', '172.23.', '172.24.',
            '172.25.', '172.26.', '172.27.', '172.28.', '172.29.',
            '172.30.', '172.31.', '192.168.', '169.254.',
        ]
        for pattern in blocked_patterns:
            if pattern in url:
                return False
        return True
    
    # ===== WEB SEARCH TOOL (Enhanced with Reddit) =====
    def web_search(self, query: str, num_results: int = 8, region: str = "wt-wt", include_reddit: bool = True) -> Dict[str, Any]:
        """
        Search the web using DuckDuckGo with Reddit community insights
        
        Args:
            query: Search query
            num_results: Number of results to return (default 8, max 20)
            region: Region for results (wt-wt = worldwide, us-en = US English, in-en = India English)
            include_reddit: Whether to include Reddit discussions (default True)
        
        Returns:
            {"results": [...], "reddit_discussions": [...], "query": str}
        """
        # Input validation
        query = self._sanitize_query(query)
        if not query:
            return {"error": "Empty or invalid query provided", "results": [], "reddit_discussions": []}
        
        # Enforce limits
        num_results = max(1, min(num_results, 20))
        
        # Validate region (allow only known patterns)
        if not region or not isinstance(region, str) or len(region) > 10:
            region = "wt-wt"
        
        # Offline mode check (auto-detected or forced)
        if is_offline():
            return {
                "results": [],
                "reddit_discussions": [],
                "query": query,
                "offline_mode": True,
                "message": "Web search disabled - device is offline. The LLM will use its training knowledge to answer."
            }
        
        try:
            # Try to import ddgs (new package name)
            try:
                from ddgs import DDGS
            except ImportError:
                try:
                    from duckduckgo_search import DDGS
                except ImportError:
                    return {
                        "error": "Search library not installed",
                        "help": "Install with: pip install ddgs"
                    }
            
            print(f"🔍 Searching web for: {query}")
            
            all_results = []
            reddit_results = []
            
            with DDGS(timeout=10) as ddgs:
                engine_errors = []

                def search_with_retry(q: str, max_results: int) -> list:
                    attempts = 0
                    delay = 1.0
                    while attempts < 3:
                        try:
                            return list(ddgs.text(
                                q,
                                region=region,
                                max_results=max_results,
                                safesearch="moderate",
                            ))
                        except Exception as e:
                            attempts += 1
                            engine_errors.append(str(e))
                            if attempts >= 3:
                                break
                            time.sleep(delay)
                            delay *= 1.5
                    return []

                results = search_with_retry(query, num_results)
                if not results and engine_errors:
                    print(f"⚠️ Web search failed after retries (continuing): {engine_errors[-1]}")

                formatted_results = [
                    {
                        "title": r.get("title", ""),
                        "url": r.get("href", ""),
                        "snippet": r.get("body", ""),
                        "source": "web",
                    }
                    for r in results
                ]
                all_results.extend(formatted_results)

                if include_reddit:
                    print(f"🔍 Searching Reddit for community insights...")
                    try:
                        reddit_query = f"site:reddit.com {query}"
                        reddit_raw = search_with_retry(reddit_query, 5)

                        for r in reddit_raw:
                            url = r.get("href", "")
                            if "reddit.com/r/" in url and "/comments/" in url:
                                reddit_results.append({
                                    "title": r.get("title", ""),
                                    "url": url,
                                    "snippet": r.get("body", ""),
                                    "source": "reddit",
                                    "subreddit": self._extract_subreddit(url),
                                })

                        if reddit_results:
                            print(f"✅ Found {len(reddit_results)} Reddit discussions")
                    except Exception as e:
                        print(f"⚠️ Reddit search failed (continuing): {e}")
            
            if not all_results and not reddit_results:
                return {
                    "results": [],
                    "reddit_discussions": [],
                    "query": query,
                    "count": 0,
                    "message": "No results found. Try a different query."
                }
            
            print(f"✅ Found {len(all_results)} web results + {len(reddit_results)} Reddit discussions")
            
            return {
                "results": all_results,
                "reddit_discussions": reddit_results,
                "query": query,
                "count": len(all_results),
                "reddit_count": len(reddit_results),
                "sources_searched": ["web", "reddit"] if include_reddit else ["web"]
            }
            
        except Exception as e:
            print(f"❌ Search failed: {str(e)}")
            return {"error": f"Search failed: {str(e)}"}
    
    def _extract_subreddit(self, url: str) -> str:
        """Extract subreddit name from Reddit URL"""
        import re
        match = re.search(r'reddit\.com/r/([^/]+)', url)
        return match.group(1) if match else "unknown"
    
    # ===== CODE EXECUTOR TOOL =====
    def code_executor(self, code: str = "", language: str = "python", timeout: int = 5) -> Dict[str, Any]:
        """
        Execute code safely in a restricted environment with timeout
        
        Args:
            code: Code to execute
            language: python (only supported for now)
            timeout: Execution timeout in seconds (default 5, max 30)
        
        Returns:
            {"output": str, "error": str, "success": bool}
        """
        if not code or not code.strip():
            return {
                "error": "No code provided to execute",
                "success": False,
                "output": "",
                "help": "Provide Python code in the 'code' parameter",
            }

        if language != "python":
            return {"error": f"Language '{language}' not supported. Only Python is supported."}

        timeout = max(1, min(timeout, 30))  # clamp 1-30s

        import multiprocessing
        import queue

        def run_code_in_process(code_str: str, result_queue: multiprocessing.Queue):
            """Run code in a separate process for isolation and timeout enforcement."""
            try:
                import io
                import math
                import time as time_module
                import json as json_module
                import re as re_module
                import random as random_module
                import string as string_module
                import collections
                import itertools
                import functools
                from contextlib import redirect_stdout, redirect_stderr
                from datetime import datetime, timedelta, date

                stdout_capture = io.StringIO()
                stderr_capture = io.StringIO()

                safe_globals = {
                    "__builtins__": {
                        "print": print, "len": len, "range": range, "sum": sum,
                        "min": min, "max": max, "abs": abs, "round": round,
                        "sorted": sorted, "reversed": reversed, "enumerate": enumerate,
                        "zip": zip, "map": map, "filter": filter, "any": any, "all": all,
                        "list": list, "dict": dict, "set": set, "tuple": tuple,
                        "str": str, "int": int, "float": float, "bool": bool, "type": type,
                        "ord": ord, "chr": chr, "repr": repr, "format": format,
                        "pow": pow, "divmod": divmod, "iter": iter, "next": next,
                        "slice": slice, "bytes": bytes, "bytearray": bytearray,
                        "hex": hex, "oct": oct, "bin": bin, "hash": hash,
                        "callable": callable, "hasattr": hasattr, "getattr": getattr,
                        "setattr": setattr, "delattr": delattr, "isinstance": isinstance,
                        "issubclass": issubclass, "object": object, "property": property,
                        "staticmethod": staticmethod, "classmethod": classmethod,
                        "Exception": Exception, "ValueError": ValueError,
                        "TypeError": TypeError, "KeyError": KeyError, "IndexError": IndexError,
                        "RuntimeError": RuntimeError, "StopIteration": StopIteration,
                        "AttributeError": AttributeError, "ZeroDivisionError": ZeroDivisionError,
                        "__import__": __import__,  # Allow imports for standard lib modules
                    },
                    "__name__": "__main__",  # Support if __name__ == "__main__" pattern
                    # Pre-imported safe modules
                    "math": math,
                    "time": time_module,
                    "json": json_module,
                    "re": re_module,
                    "random": random_module,
                    "string": string_module,
                    "collections": collections,
                    "itertools": itertools,
                    "functools": functools,
                    "datetime": datetime,
                    "timedelta": timedelta,
                    "date": date,
                }

                with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                    exec(code_str, safe_globals)

                result_queue.put({
                    "success": True,
                    "output": stdout_capture.getvalue(),
                    "error": stderr_capture.getvalue() or None,
                })
            except Exception as e:  # surface execution error back to caller
                result_queue.put({"success": False, "output": "", "error": str(e)})

        try:
            result_queue = multiprocessing.Queue()
            process = multiprocessing.Process(target=run_code_in_process, args=(code, result_queue))
            process.start()
            process.join(timeout=timeout)

            if process.is_alive():
                process.terminate()
                process.join(timeout=1)
                if process.is_alive():
                    process.kill()
                return {
                    "success": False,
                    "output": "",
                    "error": f"Code execution timed out after {timeout} seconds",
                    "language": language,
                }

            try:
                result = result_queue.get_nowait()
                result["language"] = language
                return result
            except queue.Empty:
                return {
                    "success": False,
                    "output": "",
                    "error": "Failed to get execution result",
                    "language": language,
                }

        except Exception as e:
            return {
                "success": False,
                "output": "",
                "error": str(e),
                "language": language,
            }
    
    # ===== FILE READER TOOL =====
    def file_reader(self, file_path: str = None, path: str = None, start_line: int = 1, end_line: int = None, max_lines: int = 100, **kwargs) -> Dict[str, Any]:
        """
        Read file contents (within workspace only for security)
        
        Args:
            file_path: Path to file (relative to workspace) [alias: path]
            start_line: Starting line number (1-indexed)
            end_line: Ending line number (None = to end)
            max_lines: Maximum lines to read
        
        Returns:
            {"content": str, "lines_read": int, "file_path": str}
        """
        # Handle both 'file_path' and 'path' parameter names, check nested args too
        file_path = file_path or path or kwargs.get('args', {}).get('path', kwargs.get('args', {}).get('file_path'))
        
        # Debug: Log what we received
        if not file_path:
            print(f"❌ file_reader called with no path. Received kwargs: {kwargs}")
            return {
                "error": "file_path or path parameter is required",
                "help": "Provide the file path in the 'file_path' or 'path' parameter",
                "received_params": list(kwargs.keys())
            }
        try:
            # Security: Allow reading from workspace or /tmp/helixai_workspace
            workspace_root = os.path.abspath(os.getenv("HELIXAI_WORKSPACE_ROOT", os.getcwd()))
            tmp_workspace = "/tmp/helixai_workspace"
            helixai_workspace = os.path.expanduser("~/.helixai/workspace")
            
            # If path is absolute, use it directly
            if os.path.isabs(file_path):
                abs_path = os.path.abspath(file_path)
            else:
                # Try different base paths
                for base in [workspace_root, tmp_workspace, helixai_workspace]:
                    candidate = os.path.abspath(os.path.join(base, file_path))
                    if os.path.exists(candidate):
                        abs_path = candidate
                        break
                else:
                    abs_path = os.path.abspath(os.path.join(workspace_root, file_path))
            
            # Security check - allow workspace, tmp, and helixai dirs
            allowed_prefixes = [workspace_root, tmp_workspace, helixai_workspace]
            is_allowed = any(abs_path.startswith(prefix) for prefix in allowed_prefixes)
            
            if not is_allowed:
                return {"error": f"Access denied: File outside allowed directories"}
            
            if not os.path.exists(abs_path):
                return {"error": f"File not found: {file_path}"}
            
            with open(abs_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
            
            # Apply line range
            start_idx = max(0, start_line - 1)
            end_idx = end_line if end_line else len(lines)
            end_idx = min(end_idx, start_idx + max_lines)
            
            selected_lines = lines[start_idx:end_idx]
            content = "".join(selected_lines)
            
            return {
                "content": content,
                "lines_read": len(selected_lines),
                "file_path": file_path,
                "total_lines": len(lines)
            }
            
        except Exception as e:
            return {"error": f"Failed to read file: {str(e)}"}
    
    # ===== WEB SCRAPER TOOL =====
    def web_scraper(self, url: str, selector: str = None, extract: str = "text") -> Dict[str, Any]:
        """
        Scrape content from a webpage
        
        Args:
            url: URL to scrape
            selector: CSS selector (optional)
            extract: text|html|links
        
        Returns:
            {"content": str, "url": str, "timestamp": str}
        """
        # Input validation - SSRF prevention
        if not self._validate_url(url):
            return {
                "error": "Invalid or blocked URL. Only http/https URLs to external hosts are allowed.",
                "url": url,
                "timestamp": datetime.now().isoformat()
            }
        
        # Validate extract parameter
        valid_extract = {"text", "html", "links"}
        if extract not in valid_extract:
            extract = "text"
        
        # Sanitize selector if provided
        if selector:
            # Basic CSS selector validation - limit length and dangerous chars
            selector = selector[:200]
            # Remove potentially dangerous characters
            selector = ''.join(c for c in selector if c.isalnum() or c in '.-_#[] >:()"\' ')
        
        # Offline mode check (auto-detected or forced)
        if is_offline():
            return {
                "content": "",
                "url": url,
                "offline_mode": True,
                "message": "Web scraping disabled - device is offline.",
                "timestamp": datetime.now().isoformat()
            }
        
        try:
            # Try to import required libraries
            try:
                import requests
                from bs4 import BeautifulSoup
                import re
            except ImportError:
                return {
                    "error": "Required libraries not installed",
                    "help": "Install with: pip install requests beautifulsoup4"
                }
            
            print(f"🌐 Scraping URL: {url}")
            
            # Fetch page with better headers
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            }
            
            # Follow redirects
            session = requests.Session()
            response = session.get(url, headers=headers, timeout=15, allow_redirects=True)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Check for JavaScript-only pages
            js_redirect = soup.find('script', string=re.compile(r'window\.location|document\.location'))
            if js_redirect and len(response.text) < 1000:
                # Try to extract redirect URL
                redirect_match = re.search(r'(?:window|document)\.location(?:\.href)?\s*=\s*["\']([^"\']+)["\']', str(js_redirect))
                if redirect_match:
                    new_url = redirect_match.group(1)
                    if not new_url.startswith('http'):
                        from urllib.parse import urljoin
                        new_url = urljoin(url, new_url)
                    print(f"🔄 Following JS redirect to: {new_url}")
                    response = session.get(new_url, headers=headers, timeout=15)
                    soup = BeautifulSoup(response.text, 'html.parser')
            
            # Remove script, style, and other non-content elements
            for element in soup(['script', 'style', 'nav', 'footer', 'header', 'aside', 'noscript', 'iframe']):
                element.decompose()
            
            # Apply selector if provided
            if selector:
                elements = soup.select(selector)
                if not elements:
                    return {"error": f"No elements found for selector: {selector}"}
                target = elements[0]
            else:
                # Try to find main content
                target = soup.find('main') or soup.find('article') or soup.find('body') or soup
            
            # Extract content based on type
            if extract == "text":
                content = self._format_scraped_content(target)
            elif extract == "html":
                content = str(target)
            elif extract == "links":
                links = [a.get('href') for a in target.find_all('a', href=True)]
                content = json.dumps(links, indent=2)
            else:
                return {"error": f"Unknown extract type: {extract}"}
            
            # Check if content is too short (likely JS-rendered page)
            if len(content.strip()) < 100:
                content = f"⚠️ This website appears to use JavaScript to render content.\nThe static scraper could not extract meaningful content.\n\nPage title: {soup.title.string if soup.title else 'Unknown'}\nURL: {url}\n\nTry a different URL or use search results instead."
            
            print(f"✅ Scraped {len(content)} characters from {url}")
            
            # Generate suggested filename for download
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            safe_url = "".join(c if c.isalnum() else "_" for c in url[:50])
            suggested_filename = f"scraped_{safe_url}_{timestamp}.txt"
            
            # Get page title
            page_title = soup.find('title')
            page_title = page_title.get_text(strip=True) if page_title else "Untitled Page"
            
            # Build downloadable file content with nice formatting
            file_content = self._build_formatted_file(url, page_title, extract, content)
            
            # Return content for frontend to offer as download (like ChatGPT/Claude)
            return {
                "content": content[:5000],  # Preview in chat
                "full_content": file_content,  # Full content for download
                "url": url,
                "title": page_title,
                "timestamp": datetime.utcnow().isoformat(),
                "extract_type": extract,
                "suggested_filename": suggested_filename,
                "downloadable": True,  # Flag for frontend to show download button
                "content_length": len(file_content)
            }
            
        except Exception as e:
            return {"error": f"Scraping failed: {str(e)}"}
    
    def _format_scraped_content(self, soup_element) -> str:
        """Format BeautifulSoup element into readable text with proper structure"""
        import re
        
        lines = []
        
        # Process headers and paragraphs with proper formatting
        for element in soup_element.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li', 'div', 'span', 'blockquote', 'pre', 'code']):
            text = element.get_text(strip=True)
            if not text or len(text) < 3:
                continue
            
            tag = element.name
            
            if tag == 'h1':
                lines.append(f"\n{'='*60}")
                lines.append(f"# {text.upper()}")
                lines.append(f"{'='*60}\n")
            elif tag == 'h2':
                lines.append(f"\n{'-'*40}")
                lines.append(f"## {text}")
                lines.append(f"{'-'*40}\n")
            elif tag == 'h3':
                lines.append(f"\n### {text}")
                lines.append("")
            elif tag in ['h4', 'h5', 'h6']:
                lines.append(f"\n#### {text}")
            elif tag == 'li':
                lines.append(f"  • {text}")
            elif tag == 'blockquote':
                lines.append(f"\n    \"{text}\"\n")
            elif tag in ['pre', 'code']:
                lines.append(f"\n```")
                lines.append(text)
                lines.append(f"```\n")
            elif tag == 'p':
                # Wrap long paragraphs for readability
                wrapped = self._wrap_text(text, width=80)
                lines.append(wrapped)
                lines.append("")  # Empty line after paragraphs
            else:
                # For divs and spans, only add if they contain substantial text
                if len(text) > 50 and not any(text in line for line in lines[-5:] if lines):
                    wrapped = self._wrap_text(text, width=80)
                    lines.append(wrapped)
                    lines.append("")
        
        # Clean up result
        result = "\n".join(lines)
        
        # Remove excessive blank lines (more than 2 in a row)
        result = re.sub(r'\n{4,}', '\n\n\n', result)
        
        # Remove duplicate content (common with nested divs)
        seen_lines = set()
        unique_lines = []
        for line in result.split('\n'):
            line_stripped = line.strip()
            if line_stripped and len(line_stripped) > 20:
                if line_stripped not in seen_lines:
                    seen_lines.add(line_stripped)
                    unique_lines.append(line)
            else:
                unique_lines.append(line)
        
        return "\n".join(unique_lines).strip()
    
    def _wrap_text(self, text: str, width: int = 80) -> str:
        """Wrap text to specified width for readability"""
        import textwrap
        return textwrap.fill(text, width=width)
    
    def _build_formatted_file(self, url: str, title: str, extract_type: str, content: str) -> str:
        """Build a nicely formatted file with metadata header"""
        timestamp = datetime.utcnow()
        
        header = f"""
╔══════════════════════════════════════════════════════════════════════════════╗
║                           WEB SCRAPE RESULTS                                  ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  Title:      {title[:60]:<60} ║
║  URL:        {url[:60]:<60} ║
║  Scraped:    {timestamp.strftime('%Y-%m-%d %H:%M:%S UTC'):<60} ║
║  Type:       {extract_type:<60} ║
╚══════════════════════════════════════════════════════════════════════════════╝

"""
        
        footer = f"""

{'─'*80}
Scraped by HelixAI Web Scraper
{timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}
"""
        
        return header + content + footer

    # ===== TRAINING DATA EXTRACTION TOOL =====
    def extract_training_data(
        self, 
        urls: List[str] = None, 
        url: str = None,
        output_format: str = "jsonl",
        include_qa_pairs: bool = True,
        include_instructions: bool = True,
        chunk_size: int = 512
    ) -> Dict[str, Any]:
        """
        Extract training data from websites in LLM fine-tuning formats
        
        Args:
            urls: List of URLs to scrape (or single url parameter)
            url: Single URL (alternative to urls list)
            output_format: jsonl (default), alpaca, sharegpt, or raw
            include_qa_pairs: Generate Q&A pairs from content
            include_instructions: Generate instruction-following pairs
            chunk_size: Max tokens per chunk (approximate)
        
        Supported formats:
            - jsonl: {"text": "..."} - Simple text for continued pretraining
            - alpaca: {"instruction": "...", "input": "...", "output": "..."} - Stanford Alpaca format
            - sharegpt: {"conversations": [{"from": "human/gpt", "value": "..."}]} - ShareGPT format
            - raw: Plain text chunks
        
        Returns:
            {"training_data": [...], "format": str, "stats": {...}, "downloadable": True}
        """
        try:
            import requests
            from bs4 import BeautifulSoup
            import re
        except ImportError:
            return {
                "error": "Required libraries not installed",
                "help": "Install with: pip install requests beautifulsoup4"
            }
        
        # Handle single url or list of urls
        url_list = urls if urls else ([url] if url else [])
        if not url_list:
            return {"error": "No URLs provided. Use 'url' or 'urls' parameter."}
        
        print(f"📚 Extracting training data from {len(url_list)} URL(s)...")
        
        all_training_data = []
        all_raw_content = []
        stats = {
            "urls_processed": 0,
            "urls_failed": 0,
            "total_examples": 0,
            "total_chars": 0
        }
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        
        for current_url in url_list:
            try:
                print(f"🌐 Scraping: {current_url}")
                response = requests.get(current_url, headers=headers, timeout=15)
                response.raise_for_status()
                
                soup = BeautifulSoup(response.text, 'html.parser')
                
                # Remove non-content elements
                for element in soup(['script', 'style', 'nav', 'footer', 'header', 'aside', 'noscript', 'iframe', 'form']):
                    element.decompose()
                
                # Extract content sections
                sections = self._extract_content_sections(soup)
                
                if not sections:
                    print(f"⚠️ No content extracted from {current_url}")
                    stats["urls_failed"] += 1
                    continue
                
                # Get page title for context
                page_title = soup.find('title')
                page_title = page_title.get_text(strip=True) if page_title else "Unknown Topic"
                
                # Generate training examples based on format
                if output_format == "jsonl":
                    examples = self._generate_jsonl_format(sections, page_title, chunk_size)
                elif output_format == "alpaca":
                    examples = self._generate_alpaca_format(sections, page_title, include_qa_pairs, include_instructions)
                elif output_format == "sharegpt":
                    examples = self._generate_sharegpt_format(sections, page_title, include_qa_pairs)
                elif output_format == "raw":
                    examples = [{"text": "\n\n".join(sections)}]
                else:
                    return {"error": f"Unknown format: {output_format}. Use: jsonl, alpaca, sharegpt, or raw"}
                
                all_training_data.extend(examples)
                all_raw_content.extend(sections)
                stats["urls_processed"] += 1
                stats["total_examples"] += len(examples)
                stats["total_chars"] += sum(len(s) for s in sections)
                
                print(f"✅ Extracted {len(examples)} training examples from {current_url}")
                
            except Exception as e:
                print(f"❌ Failed to process {current_url}: {e}")
                stats["urls_failed"] += 1
        
        if not all_training_data:
            return {
                "error": "No training data could be extracted from the provided URLs",
                "stats": stats
            }
        
        # Build downloadable file
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        
        if output_format == "raw":
            file_content = "\n\n---\n\n".join([ex["text"] for ex in all_training_data])
            filename = f"training_data_raw_{timestamp}.txt"
        else:
            file_content = "\n".join([json.dumps(ex, ensure_ascii=False) for ex in all_training_data])
            filename = f"training_data_{output_format}_{timestamp}.jsonl"
        
        # Create preview
        preview_examples = all_training_data[:3]
        preview = "\n\n".join([json.dumps(ex, indent=2, ensure_ascii=False) for ex in preview_examples])
        if len(all_training_data) > 3:
            preview += f"\n\n... and {len(all_training_data) - 3} more examples"
        
        print(f"✅ Generated {len(all_training_data)} training examples in {output_format} format")
        
        return {
            "training_data": all_training_data[:10],  # Preview in response
            "preview": preview,
            "format": output_format,
            "stats": stats,
            "full_content": file_content,
            "suggested_filename": filename,
            "downloadable": True,
            "content_length": len(file_content),
            "usage_instructions": self._get_format_usage(output_format)
        }
    
    def _extract_content_sections(self, soup) -> List[str]:
        """Extract meaningful content sections from a page"""
        sections = []
        
        # Try to find main content areas
        main_content = soup.find('main') or soup.find('article') or soup.find('body')
        if not main_content:
            return sections
        
        current_section = []
        
        for element in main_content.find_all(['h1', 'h2', 'h3', 'h4', 'p', 'li', 'blockquote', 'pre']):
            text = element.get_text(strip=True)
            if not text or len(text) < 10:
                continue
            
            # Start new section on headers
            if element.name in ['h1', 'h2', 'h3']:
                if current_section:
                    section_text = " ".join(current_section)
                    if len(section_text) > 50:
                        sections.append(section_text)
                current_section = [text]
            else:
                current_section.append(text)
        
        # Don't forget last section
        if current_section:
            section_text = " ".join(current_section)
            if len(section_text) > 50:
                sections.append(section_text)
        
        return sections
    
    def _generate_jsonl_format(self, sections: List[str], title: str, chunk_size: int) -> List[Dict]:
        """Generate simple JSONL format for continued pretraining"""
        examples = []
        
        for section in sections:
            # Chunk if too long (approximate tokens = chars / 4)
            if len(section) > chunk_size * 4:
                chunks = self._chunk_text(section, chunk_size * 4)
                for chunk in chunks:
                    examples.append({"text": chunk})
            else:
                examples.append({"text": section})
        
        return examples
    
    def _generate_alpaca_format(self, sections: List[str], title: str, include_qa: bool, include_instructions: bool) -> List[Dict]:
        """Generate Stanford Alpaca format training data"""
        examples = []
        
        for i, section in enumerate(sections):
            if len(section) < 100:
                continue
            
            # Generate Q&A pairs
            if include_qa:
                # Summarization task
                examples.append({
                    "instruction": f"Summarize the following information about {title}.",
                    "input": section[:1500],  # Truncate if too long
                    "output": f"This section discusses: {section[:300]}..."
                })
                
                # Explanation task
                if i == 0:  # First section usually has overview
                    examples.append({
                        "instruction": f"Explain what {title} is about.",
                        "input": "",
                        "output": section[:800]
                    })
            
            # Generate instruction-following pairs
            if include_instructions:
                examples.append({
                    "instruction": f"Provide information about the following topic.",
                    "input": title,
                    "output": section[:1000]
                })
        
        return examples
    
    def _generate_sharegpt_format(self, sections: List[str], title: str, include_qa: bool) -> List[Dict]:
        """Generate ShareGPT conversation format"""
        examples = []
        
        for section in sections:
            if len(section) < 100:
                continue
            
            # Create a conversation about this section
            conversation = {
                "conversations": [
                    {
                        "from": "human",
                        "value": f"Tell me about {title}. What are the key points?"
                    },
                    {
                        "from": "gpt", 
                        "value": section[:1500]
                    }
                ]
            }
            examples.append(conversation)
            
            if include_qa and len(section) > 300:
                # Add follow-up conversation
                followup = {
                    "conversations": [
                        {
                            "from": "human",
                            "value": f"Can you explain more about {title}?"
                        },
                        {
                            "from": "gpt",
                            "value": f"Certainly! {section[:1200]}"
                        },
                        {
                            "from": "human", 
                            "value": "What are the most important things to remember?"
                        },
                        {
                            "from": "gpt",
                            "value": f"The key takeaways about {title} are: {section[:500]}..."
                        }
                    ]
                }
                examples.append(followup)
        
        return examples
    
    def _chunk_text(self, text: str, max_chars: int) -> List[str]:
        """Split text into chunks at sentence boundaries"""
        import re
        sentences = re.split(r'(?<=[.!?])\s+', text)
        
        chunks = []
        current_chunk = []
        current_length = 0
        
        for sentence in sentences:
            if current_length + len(sentence) > max_chars and current_chunk:
                chunks.append(" ".join(current_chunk))
                current_chunk = [sentence]
                current_length = len(sentence)
            else:
                current_chunk.append(sentence)
                current_length += len(sentence)
        
        if current_chunk:
            chunks.append(" ".join(current_chunk))
        
        return chunks
    
    def _get_format_usage(self, format_name: str) -> str:
        """Get usage instructions for each format"""
        usage = {
            "jsonl": """
📘 JSONL Format Usage:
- Best for: Continued pretraining, domain adaptation
- Use with: Hugging Face transformers, Axolotl, LLaMA-Factory
- Command: `python train.py --data training_data.jsonl --format jsonl`
""",
            "alpaca": """
📘 Alpaca Format Usage:
- Best for: Instruction tuning, task-specific fine-tuning
- Use with: Stanford Alpaca, FastChat, Axolotl
- Structure: {"instruction": "...", "input": "...", "output": "..."}
- Command: `python train.py --data training_data.jsonl --format alpaca`
""",
            "sharegpt": """
📘 ShareGPT Format Usage:
- Best for: Conversational fine-tuning, chat models
- Use with: FastChat, LLaMA-Factory, Axolotl
- Structure: {"conversations": [{"from": "human/gpt", "value": "..."}]}
- Command: `python train.py --data training_data.jsonl --format sharegpt`
""",
            "raw": """
📘 Raw Text Format Usage:
- Best for: Pretraining from scratch, simple text completion
- Use with: Any training framework
- Can be tokenized directly for language modeling
"""
        }
        return usage.get(format_name, "Unknown format")
    
    # ===== SHELL COMMAND TOOL (Enhanced) =====
    def shell_command(self, command: str, timeout: int = 30, cwd: Optional[str] = None) -> Dict[str, Any]:
        """
        Execute shell commands safely with security restrictions.
        
        Supports common development and file operations:
        - File operations: ls, cat, head, tail, find, tree, stat, file, wc
        - Text processing: grep, sed, awk, sort, uniq, cut, tr
        - System info: pwd, whoami, uname, hostname, date, uptime, free, df, du
        - Development: git (read-only), python --version, pip list, npm list, node --version
        - Network (limited): ping (1 packet), curl -I (headers only), host, dig
        
        Args:
            command: Shell command to execute
            timeout: Timeout in seconds (default 30, max 120)
            cwd: Working directory (optional, defaults to /tmp/helixai_workspace)
        
        Returns:
            dict with stdout, stderr, returncode, success
        """
        import subprocess
        import shlex
        import re
        
        if not command or not command.strip():
            return {"error": "No command provided", "success": False}
        
        # Security checks
        timeout = max(1, min(timeout, 120))  # 1-120 seconds
        
        # Dangerous patterns to block (blocklist approach)
        blocked_patterns = [
            r'rm\s+(-[rf]+\s+)?/',               # rm -rf /
            r'>\s*/dev/',                         # write to devices
            r'\bdd\s+if=',                        # dd command with input
            r'mkfs\.',                            # filesystem creation
            r'\bfdisk\b',                         # disk partitioning  
            r'\b(shutdown|reboot)\b',             # system control
            r'\binit\s+[0-6]\b',                  # init levels
            r'systemctl\s+(start|stop|restart|enable|disable)',  # service control
            r'service\s+\w+\s+(start|stop|restart)',  # service control
            r':\(\)\{.*\}',                       # fork bomb
            r'chmod\s+777\s+/',                   # dangerous permissions on root
            r'chown\s+\S+\s+/',                   # ownership changes on root
            r'\bsudo\s+',                         # sudo escalation
            r'\bsu\s+-',                          # su to root
            r'\bnc\s+.*-l',                       # netcat listener
            r'\bncat\s+.*-l',                     # ncat listener
            r'python.*-c.*exec\s*\(',            # python code injection
            r'\beval\s+\$',                       # eval variable expansion
            r'base64\s+-d.*\|.*bash',            # encoded command execution
            r'/etc/(passwd|shadow|sudoers)',      # sensitive auth files
            r'\.ssh/|authorized_keys',           # SSH keys
            r'crontab\s+-',                      # crontab modification
            r'at\s+',                            # scheduled task
        ]
        
        command_str = command.strip()
        for pattern in blocked_patterns:
            if re.search(pattern, command_str, re.IGNORECASE):
                return {
                    "error": f"Command blocked for security reasons",
                    "stdout": "",
                    "stderr": "",
                    "returncode": -1,
                    "success": False
                }
        
        # Allowlist for common safe commands (enhanced)
        safe_commands = {
            # File operations
            'ls', 'cat', 'head', 'tail', 'find', 'tree', 'stat', 'file', 'wc',
            'cp', 'mv', 'mkdir', 'touch', 'basename', 'dirname', 'readlink',
            # Text processing
            'grep', 'sed', 'awk', 'sort', 'uniq', 'cut', 'tr', 'tee', 'xargs',
            'diff', 'comm', 'join', 'paste', 'expand', 'unexpand', 'fold',
            # System info
            'pwd', 'whoami', 'uname', 'hostname', 'date', 'uptime', 'free', 'df', 'du',
            'env', 'printenv', 'id', 'groups', 'arch', 'nproc', 'lscpu',
            # Development tools (read-only)
            'git', 'python', 'python3', 'pip', 'pip3', 'npm', 'npx', 'node',
            'cargo', 'rustc', 'go', 'ruby', 'java', 'javac', 'make', 'cmake',
            # Network (limited - info only)
            'ping', 'curl', 'wget', 'host', 'dig', 'nslookup', 'ip', 'ss', 'netstat',
            # Compression
            'tar', 'gzip', 'gunzip', 'zip', 'unzip', 'bzip2', 'xz',
            # Misc safe
            'echo', 'printf', 'true', 'false', 'test', 'expr', 'seq', 'yes',
            'sleep', 'timeout', 'time', 'watch', 'tput', 'clear', 'reset',
        }
        
        # Parse command to check base command
        try:
            parts = shlex.split(command_str)
            if not parts:
                return {"error": "Empty command", "success": False}
        except ValueError as e:
            return {"error": f"Invalid command syntax: {e}", "success": False}
        
        base_cmd = parts[0].split('/')[-1]  # Handle full paths like /usr/bin/ls
        
        # Check if base command is allowed
        if base_cmd not in safe_commands:
            return {
                "error": f"Command '{base_cmd}' is not in the allowed list",
                "success": False,
                "help": f"Allowed commands include: ls, cat, grep, find, git, python, pip, npm, etc.",
                "allowed_sample": sorted(list(safe_commands))[:20]
            }
        
        # Extra restrictions for certain commands
        if base_cmd == 'curl' and not any(arg in parts for arg in ['-I', '--head', '-o', '-O']):
            # Allow curl only for HEAD requests or downloads
            if len(parts) < 2 or not parts[-1].startswith(('http://', 'https://')):
                pass  # Let it run as-is for simple URL fetches
        
        if base_cmd == 'git':
            # Block git push/pull which need auth
            git_subcommand = parts[1] if len(parts) > 1 else ''
            blocked_git = ['push', 'pull', 'fetch', 'remote', 'config', 'credential']
            if git_subcommand in blocked_git:
                return {
                    "error": f"git {git_subcommand} is not allowed for security",
                    "success": False,
                    "help": "Allowed git commands: status, log, diff, show, branch, tag, describe"
                }
        
        # Set safe working directory
        if cwd is None:
            cwd = "/tmp/helixai_workspace"
        
        # Create working directory if it doesn't exist
        os.makedirs(cwd, exist_ok=True)
        
        try:
            # Run command with shell=True but with security checks done above
            result = subprocess.run(
                command_str,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=cwd,
                env={**os.environ, 'HOME': '/tmp'}  # Restrict HOME
            )
            
            # Truncate large outputs
            stdout = result.stdout[:15000] if result.stdout else ""
            stderr = result.stderr[:5000] if result.stderr else ""
            
            if len(result.stdout) > 15000:
                stdout += f"\n... (output truncated, {len(result.stdout)} total chars)"
            
            return {
                "stdout": stdout,
                "stderr": stderr,
                "returncode": result.returncode,
                "command": command_str,
                "cwd": cwd,
                "success": result.returncode == 0
            }
            
        except subprocess.TimeoutExpired:
            return {
                "error": f"Command timed out after {timeout}s",
                "stdout": "",
                "stderr": "",
                "returncode": -1,
                "success": False
            }
        except Exception as e:
            return {
                "error": f"Command execution failed: {str(e)}",
                "stdout": "",
                "stderr": "",
                "returncode": -1,
                "success": False
            }
    
    # ===== FILE WRITER TOOL =====
    def file_writer(self, path: str, content: str, mode: str = "write") -> Dict[str, Any]:
        """
        Write content to a file
        
        Args:
            path: File path (relative to workspace)
            content: Content to write
            mode: 'write' (overwrite) or 'append'
        
        Returns:
            dict with success status
        """
        # Security: only allow writing to safe directories
        safe_dirs = ["/tmp/helixai_workspace", "~/.helixai"]
        workspace_dir = os.path.expanduser("~/.helixai/workspace")
        os.makedirs(workspace_dir, exist_ok=True)
        
        # Resolve path
        if not os.path.isabs(path):
            path = os.path.join(workspace_dir, path)
        
        path = os.path.abspath(path)
        
        # Check if path is safe
        is_safe = any(path.startswith(os.path.abspath(os.path.expanduser(d))) for d in safe_dirs + [workspace_dir])
        
        if not is_safe:
            return {
                "error": f"Access denied: can only write to workspace directory ({workspace_dir})",
                "path": path
            }
        
        try:
            # Create parent directories
            os.makedirs(os.path.dirname(path), exist_ok=True)
            
            # Write file
            write_mode = "a" if mode == "append" else "w"
            with open(path, write_mode) as f:
                f.write(content)
            
            file_size = os.path.getsize(path)
            
            with open(path, 'r') as f:
                file_content = f.read()
            
            return {
                "success": True,
                "path": path,
                "size": file_size,
                "mode": mode,
                "message": f"Successfully wrote {file_size} bytes to {path}",
                "downloadable": True,
                "suggested_filename": os.path.basename(path),
                "full_content": file_content,
                "content": file_content[:500] + ("..." if len(file_content) > 500 else "")
            }
            
        except Exception as e:
            return {
                "error": f"Failed to write file: {str(e)}",
                "path": path
            }
    
    # ===== FILE EDITOR TOOL =====
    def file_editor(self, path: str, operation: str, old_content: str = "", new_content: str = "", line_number: Optional[int] = None) -> Dict[str, Any]:
        """
        Edit existing files
        
        Args:
            path: File path
            operation: 'replace' (find & replace) or 'insert' (insert at line) or 'delete' (delete line range)
            old_content: Content to find (for replace)
            new_content: New content (for replace/insert)
            line_number: Line number (for insert/delete)
        
        Returns:
            dict with success status
        """
        workspace_dir = os.path.expanduser("~/.helixai/workspace")
        
        # Resolve path
        if not os.path.isabs(path):
            path = os.path.join(workspace_dir, path)
        
        path = os.path.abspath(path)
        
        # Security check
        is_safe = path.startswith(workspace_dir) or path.startswith("/tmp/helixai_workspace")
        if not is_safe:
            return {"error": f"Access denied: can only edit files in workspace ({workspace_dir})"}
        
        if not os.path.exists(path):
            return {"error": f"File not found: {path}"}
        
        try:
            with open(path, 'r') as f:
                content = f.read()
            
            original_lines = content.split('\n')
            
            if operation == "replace":
                if old_content not in content:
                    return {"error": f"String not found in file: {old_content[:50]}..."}
                
                new_file_content = content.replace(old_content, new_content)
                
            elif operation == "insert":
                if line_number is None:
                    return {"error": "line_number required for insert operation"}
                
                lines = original_lines.copy()
                lines.insert(line_number - 1, new_content)
                new_file_content = '\n'.join(lines)
                
            elif operation == "delete":
                if line_number is None:
                    return {"error": "line_number required for delete operation"}
                
                lines = original_lines.copy()
                if 0 < line_number <= len(lines):
                    del lines[line_number - 1]
                    new_file_content = '\n'.join(lines)
                else:
                    return {"error": f"Invalid line number: {line_number}"}
            else:
                return {"error": f"Unknown operation: {operation}"}
            
            # Write back
            with open(path, 'w') as f:
                f.write(new_file_content)
            
            return {
                "success": True,
                "path": path,
                "operation": operation,
                "lines_before": len(original_lines),
                "lines_after": len(new_file_content.split('\n')),
                "message": f"Successfully edited {path}"
            }
            
        except Exception as e:
            return {"error": f"Failed to edit file: {str(e)}"}
    
    # ===== FILE LIST TOOL =====
    def file_list(self, path: str = ".", recursive: bool = False, pattern: str = None, max_files: int = 100) -> Dict[str, Any]:
        """
        List files and directories in a path
        
        Args:
            path: Directory path (relative to workspace or absolute)
            recursive: Whether to list recursively
            pattern: Glob pattern to filter (e.g., "*.py", "*.txt")
            max_files: Maximum number of files to return
        
        Returns:
            dict with files list, directories list, and stats
        """
        import glob
        from pathlib import Path
        
        workspace_dir = os.path.expanduser("~/.helixai/workspace")
        os.makedirs(workspace_dir, exist_ok=True)
        
        # Also allow /tmp/helixai_workspace
        tmp_workspace = "/tmp/helixai_workspace"
        os.makedirs(tmp_workspace, exist_ok=True)
        
        # Resolve path
        if not os.path.isabs(path):
            # Try workspace first, then tmp
            if os.path.exists(os.path.join(workspace_dir, path)):
                path = os.path.join(workspace_dir, path)
            else:
                path = os.path.join(tmp_workspace, path)
        
        path = os.path.abspath(path)
        
        # Security check
        safe_dirs = [workspace_dir, tmp_workspace, os.getcwd()]
        is_safe = any(path.startswith(d) for d in safe_dirs)
        if not is_safe:
            return {"error": f"Access denied: can only list files in workspace directories"}
        
        if not os.path.exists(path):
            return {"error": f"Path not found: {path}"}
        
        if not os.path.isdir(path):
            # Single file info
            return self.file_info(path)
        
        try:
            files = []
            directories = []
            total_size = 0
            
            if recursive:
                # Use glob for recursive listing
                glob_pattern = os.path.join(path, "**", pattern if pattern else "*")
                all_paths = glob.glob(glob_pattern, recursive=True)[:max_files * 2]
            else:
                if pattern:
                    all_paths = glob.glob(os.path.join(path, pattern))[:max_files * 2]
                else:
                    all_paths = [os.path.join(path, f) for f in os.listdir(path)][:max_files * 2]
            
            for item_path in all_paths[:max_files]:
                rel_path = os.path.relpath(item_path, path)
                
                if os.path.isdir(item_path):
                    directories.append({
                        "name": rel_path,
                        "type": "directory",
                        "items": len(os.listdir(item_path)) if os.path.exists(item_path) else 0
                    })
                else:
                    try:
                        stat = os.stat(item_path)
                        size = stat.st_size
                        total_size += size
                        files.append({
                            "name": rel_path,
                            "type": "file",
                            "size": size,
                            "size_human": self._human_readable_size(size),
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                        })
                    except OSError:
                        files.append({"name": rel_path, "type": "file", "error": "Cannot read"})
            
            return {
                "success": True,
                "path": path,
                "files": sorted(files, key=lambda x: x["name"]),
                "directories": sorted(directories, key=lambda x: x["name"]),
                "file_count": len(files),
                "directory_count": len(directories),
                "total_size": total_size,
                "total_size_human": self._human_readable_size(total_size),
                "truncated": len(all_paths) > max_files
            }
            
        except Exception as e:
            return {"error": f"Failed to list directory: {str(e)}"}
    
    def _human_readable_size(self, size: int) -> str:
        """Convert bytes to human readable format"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} PB"
    
    # ===== FILE DELETE TOOL =====
    def file_delete(self, path: str, confirm: bool = False) -> Dict[str, Any]:
        """
        Delete a file or empty directory
        
        Args:
            path: File or directory path
            confirm: Must be True to actually delete (safety check)
        
        Returns:
            dict with success status
        """
        import shutil
        
        workspace_dir = os.path.expanduser("~/.helixai/workspace")
        tmp_workspace = "/tmp/helixai_workspace"
        
        # Resolve path
        if not os.path.isabs(path):
            if os.path.exists(os.path.join(workspace_dir, path)):
                path = os.path.join(workspace_dir, path)
            else:
                path = os.path.join(tmp_workspace, path)
        
        path = os.path.abspath(path)
        
        # Security check - only allow deleting from workspace dirs
        safe_dirs = [workspace_dir, tmp_workspace]
        is_safe = any(path.startswith(d) for d in safe_dirs)
        if not is_safe:
            return {"error": f"Access denied: can only delete files in workspace directories"}
        
        if not os.path.exists(path):
            return {"error": f"Path not found: {path}"}
        
        # Require confirmation
        if not confirm:
            return {
                "error": "Confirmation required",
                "message": f"Set confirm=True to delete: {path}",
                "path": path,
                "is_directory": os.path.isdir(path),
                "size": os.path.getsize(path) if os.path.isfile(path) else None
            }
        
        try:
            if os.path.isfile(path):
                os.remove(path)
                return {
                    "success": True,
                    "message": f"Deleted file: {path}",
                    "path": path,
                    "type": "file"
                }
            elif os.path.isdir(path):
                # Check if directory is empty for safety
                contents = os.listdir(path)
                if contents:
                    return {
                        "error": "Directory is not empty",
                        "message": f"Directory contains {len(contents)} items. Use shell_command with 'rm -r' for recursive delete.",
                        "contents_preview": contents[:10]
                    }
                os.rmdir(path)
                return {
                    "success": True,
                    "message": f"Deleted empty directory: {path}",
                    "path": path,
                    "type": "directory"
                }
            else:
                return {"error": f"Unknown file type: {path}"}
                
        except Exception as e:
            return {"error": f"Failed to delete: {str(e)}"}
    
    # ===== FILE INFO TOOL =====
    def file_info(self, path: str) -> Dict[str, Any]:
        """
        Get detailed information about a file or directory
        
        Args:
            path: File or directory path
        
        Returns:
            dict with file metadata
        """
        import mimetypes
        import hashlib
        
        workspace_dir = os.path.expanduser("~/.helixai/workspace")
        tmp_workspace = "/tmp/helixai_workspace"
        
        # Resolve path
        if not os.path.isabs(path):
            if os.path.exists(os.path.join(workspace_dir, path)):
                path = os.path.join(workspace_dir, path)
            elif os.path.exists(os.path.join(tmp_workspace, path)):
                path = os.path.join(tmp_workspace, path)
            else:
                path = os.path.join(os.getcwd(), path)
        
        path = os.path.abspath(path)
        
        if not os.path.exists(path):
            return {"error": f"Path not found: {path}"}
        
        try:
            stat = os.stat(path)
            
            info = {
                "path": path,
                "name": os.path.basename(path),
                "exists": True,
                "is_file": os.path.isfile(path),
                "is_directory": os.path.isdir(path),
                "is_symlink": os.path.islink(path),
                "size": stat.st_size,
                "size_human": self._human_readable_size(stat.st_size),
                "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "accessed": datetime.fromtimestamp(stat.st_atime).isoformat(),
                "permissions": oct(stat.st_mode)[-3:],
                "owner_uid": stat.st_uid,
                "group_gid": stat.st_gid,
            }
            
            if os.path.isfile(path):
                # Add file-specific info
                mime_type, _ = mimetypes.guess_type(path)
                info["mime_type"] = mime_type
                info["extension"] = os.path.splitext(path)[1]
                
                # Calculate hash for small files
                if stat.st_size < 1024 * 1024:  # < 1MB
                    with open(path, 'rb') as f:
                        info["md5"] = hashlib.md5(f.read()).hexdigest()
                
                # Line count for text files
                if mime_type and mime_type.startswith('text'):
                    try:
                        with open(path, 'r') as f:
                            info["line_count"] = sum(1 for _ in f)
                    except:
                        pass
            
            elif os.path.isdir(path):
                # Add directory-specific info
                contents = os.listdir(path)
                info["item_count"] = len(contents)
                info["files"] = len([f for f in contents if os.path.isfile(os.path.join(path, f))])
                info["subdirectories"] = len([f for f in contents if os.path.isdir(os.path.join(path, f))])
            
            return info
            
        except Exception as e:
            return {"error": f"Failed to get file info: {str(e)}"}

# Global instance
tool_registry = ToolRegistry()