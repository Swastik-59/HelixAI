"""
Self-Correction & Replanning Engine

Detects failures and generates alternative task sequences mid-execution.
Enables the agent to recover from errors by:
- Analyzing failed tasks and their errors
- Generating alternative strategies
- Creating recovery plans dynamically
- Learning from failures
"""

import json
import re
from typing import List, Dict, Any, Optional
import httpx
import os

from orchestrator.core.agent_brain import OLLAMA_URL, PLANNER_MODEL


class FailureAnalysis:
    """Analysis of why a task failed"""
    def __init__(
        self,
        failure_type: str,
        root_cause: str,
        alternative_strategies: List[str],
        confidence: float,
    ):
        self.failure_type = failure_type
        self.root_cause = root_cause
        self.alternative_strategies = alternative_strategies
        self.confidence = confidence


class RecoveryPlan:
    """Plan to recover from a failure"""
    def __init__(
        self,
        strategy: str,
        new_steps: List[Dict[str, Any]],
        explanation: str,
        estimated_success: float,
    ):
        self.strategy = strategy
        self.new_steps = new_steps
        self.explanation = explanation
        self.estimated_success = estimated_success


def classify_failure(task_data: Dict[str, Any], error: str) -> str:
    """Classify the type of failure"""
    error_lower = error.lower()
    
    # Network/connectivity failures
    if any(x in error_lower for x in ["connection", "timeout", "network", "dns", "unreachable"]):
        return "network_error"
    
    # Tool-specific failures
    if any(x in error_lower for x in ["no results", "empty", "nothing found", "0 results"]):
        return "empty_results"
    
    if "web_search" in str(task_data.get("task_type", "")) or "web_search" in str(task_data.get("input_data", {}).get("tool", "")):
        if any(x in error_lower for x in ["blocked", "rate limit", "403", "429"]):
            return "search_blocked"
    
    if "web_scraper" in str(task_data.get("task_type", "")) or "web_scraper" in str(task_data.get("input_data", {}).get("tool", "")):
        if any(x in error_lower for x in ["javascript", "dynamic", "react", "spa"]):
            return "dynamic_content"
        if any(x in error_lower for x in ["404", "not found", "invalid url"]):
            return "invalid_url"
    
    if "code_executor" in str(task_data.get("task_type", "")):
        if any(x in error_lower for x in ["syntax", "indentation", "invalid syntax"]):
            return "code_syntax_error"
        if any(x in error_lower for x in ["runtime", "exception", "error"]):
            return "code_runtime_error"
    
    # LLM failures
    if "llm" in str(task_data.get("task_type", "")):
        if any(x in error_lower for x in ["model not found", "ollama", "unavailable"]):
            return "llm_unavailable"
        if any(x in error_lower for x in ["context", "too long", "token limit"]):
            return "context_overflow"
    
    # RAG failures
    if "rag" in str(task_data.get("task_type", "")):
        if any(x in error_lower for x in ["no documents", "empty collection"]):
            return "no_documents"
    
    # Generic
    return "unknown_error"


def get_alternative_strategy(failure_type: str, task_data: Dict[str, Any]) -> List[str]:
    """Suggest alternative strategies based on failure type"""
    strategies = []
    
    if failure_type == "empty_results":
        strategies.append("try_web_scraper_instead")
        strategies.append("broaden_search_query")
        strategies.append("use_llm_knowledge")
    
    elif failure_type == "search_blocked":
        strategies.append("use_llm_knowledge")
        strategies.append("skip_web_search")
    
    elif failure_type == "dynamic_content":
        strategies.append("use_web_search_instead")
        strategies.append("find_alternative_source")
    
    elif failure_type == "invalid_url":
        strategies.append("search_for_correct_url")
        strategies.append("use_web_search")
    
    elif failure_type == "code_syntax_error":
        strategies.append("fix_code_with_llm")
        strategies.append("simplify_code")
    
    elif failure_type == "code_runtime_error":
        strategies.append("debug_with_llm")
        strategies.append("try_alternative_approach")
    
    elif failure_type == "llm_unavailable":
        strategies.append("wait_and_retry")
        strategies.append("use_simpler_model")
    
    elif failure_type == "no_documents":
        strategies.append("use_llm_knowledge")
        strategies.append("web_search_instead")
    
    elif failure_type == "network_error":
        strategies.append("retry_with_backoff")
        strategies.append("use_cached_data")
        strategies.append("use_llm_knowledge")
    
    else:
        # Generic fallbacks
        strategies.append("retry_with_modified_params")
        strategies.append("use_llm_reasoning")
    
    return strategies


async def analyze_failure(
    task_data: Dict[str, Any],
    error: str,
    parent_outputs: Optional[Dict[str, Any]] = None,
) -> FailureAnalysis:
    """Analyze a failed task and determine why it failed"""
    
    failure_type = classify_failure(task_data, error)
    strategies = get_alternative_strategy(failure_type, task_data)
    
    # Use LLM to provide deeper analysis for complex failures
    if failure_type == "unknown_error" or len(strategies) == 0:
        llm_analysis = await _llm_analyze_failure(task_data, error)
        if llm_analysis:
            return llm_analysis
    
    return FailureAnalysis(
        failure_type=failure_type,
        root_cause=error,
        alternative_strategies=strategies,
        confidence=0.7,
    )


async def _llm_analyze_failure(task_data: Dict[str, Any], error: str) -> Optional[FailureAnalysis]:
    """Use LLM to analyze complex failures"""
    
    prompt = f"""Analyze this task failure:

Task Type: {task_data.get('task_type', 'unknown')}
Input: {json.dumps(task_data.get('input_data', {}), indent=2)}
Error: {error}

Determine:
1. Root cause of failure
2. Alternative strategies to accomplish the goal
3. Confidence in diagnosis (0.0-1.0)

Output JSON:
{{
  "failure_type": "descriptive_name",
  "root_cause": "explanation",
  "alternative_strategies": ["strategy1", "strategy2"],
  "confidence": 0.8
}}
"""
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": PLANNER_MODEL,
                    "prompt": prompt,
                    "system": "You are a debugging expert analyzing task failures. Be concise.",
                    "stream": False,
                    "options": {"temperature": 0.2, "num_predict": 512},
                }
            )
            
            if response.status_code == 200:
                result = response.json()
                raw_response = result.get("response", "")
                
                # Extract JSON
                json_match = re.search(r'\{[\s\S]*\}', raw_response)
                if json_match:
                    data = json.loads(json_match.group())
                    return FailureAnalysis(
                        failure_type=data.get("failure_type", "unknown"),
                        root_cause=data.get("root_cause", error),
                        alternative_strategies=data.get("alternative_strategies", []),
                        confidence=float(data.get("confidence", 0.5)),
                    )
    except Exception as e:
        print(f"⚠️ LLM failure analysis failed: {e}")
    
    return None


async def create_recovery_plan(
    user_message: str,
    failed_task: Dict[str, Any],
    failure_analysis: FailureAnalysis,
    conversation_history: Optional[List[Dict]] = None,
) -> Optional[RecoveryPlan]:
    """Generate a recovery plan based on failure analysis"""
    
    # Pick the best strategy
    if not failure_analysis.alternative_strategies:
        return None
    
    primary_strategy = failure_analysis.alternative_strategies[0]
    
    # Map strategy to concrete steps
    recovery_steps = _strategy_to_steps(
        primary_strategy,
        user_message,
        failed_task,
        failure_analysis,
    )
    
    if not recovery_steps:
        # Fallback: use LLM to generate recovery plan
        recovery_steps = await _llm_generate_recovery(
            user_message,
            failed_task,
            failure_analysis,
        )
    
    if not recovery_steps:
        return None
    
    return RecoveryPlan(
        strategy=primary_strategy,
        new_steps=recovery_steps,
        explanation=f"Recovering from {failure_analysis.failure_type} using {primary_strategy}",
        estimated_success=failure_analysis.confidence,
    )


def _strategy_to_steps(
    strategy: str,
    user_message: str,
    failed_task: Dict[str, Any],
    failure_analysis: FailureAnalysis,
) -> Optional[List[Dict[str, Any]]]:
    """Convert a strategy name into concrete workflow steps"""
    
    steps = []
    
    if strategy == "try_web_scraper_instead":
        # If web_search failed, try scraping a relevant URL
        steps.append({
            "id": 1,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_search",
                "query": user_message,
                "description": "Search for a relevant URL first",
            },
            "depends_on": [],
        })
        steps.append({
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_scraper",
                "description": "Scrape the URL from search results",
                "extract_url_from_parent": True,
            },
            "depends_on": [1],
        })
        steps.append({
            "id": 3,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "Synthesize the scraped content into a helpful answer.",
                "description": "Final synthesis",
            },
            "depends_on": [2],
        })
    
    elif strategy == "use_web_search_instead":
        steps.append({
            "id": 1,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_search",
                "query": user_message,
                "description": "Search instead of scraping",
            },
            "depends_on": [],
        })
        steps.append({
            "id": 2,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "Use the search results to answer.",
                "description": "Final synthesis",
            },
            "depends_on": [1],
        })
    
    elif strategy == "use_llm_knowledge":
        # Skip tools, use LLM directly
        steps.append({
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": (
                    "Answer based on your training knowledge. "
                    "External tools failed, so rely on what you know. "
                    "If you're uncertain, say so."
                ),
                "description": "LLM-only response (tools unavailable)",
            },
            "depends_on": [],
        })
    
    elif strategy == "fix_code_with_llm":
        # Extract the broken code and ask LLM to fix it
        broken_code = failed_task.get("input_data", {}).get("code", "")
        error_msg = failure_analysis.root_cause
        
        steps.append({
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Fix this Python code:\n\n```python\n{broken_code}\n```\n\nError: {error_msg}",
                "system_prompt": "You are a Python debugging expert. Fix the code and return only the corrected code.",
                "description": "Fix broken code",
                "llm_role": "coder",
            },
            "depends_on": [],
        })
        steps.append({
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "code_executor",
                "description": "Execute the fixed code",
                "extract_code_from_parent": True,
            },
            "depends_on": [1],
        })
        steps.append({
            "id": 3,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "Explain the code execution results.",
                "description": "Final synthesis",
            },
            "depends_on": [2],
        })
    
    elif strategy == "broaden_search_query":
        # Try a more general search
        original_query = failed_task.get("input_data", {}).get("query", user_message)
        # Extract key terms (simple heuristic)
        words = original_query.split()
        broader_query = " ".join(words[:5]) if len(words) > 5 else original_query
        
        steps.append({
            "id": 1,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_search",
                "query": broader_query,
                "description": "Broader search query",
            },
            "depends_on": [],
        })
        steps.append({
            "id": 2,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "Use the search results to answer.",
                "description": "Final synthesis",
            },
            "depends_on": [1],
        })
    
    else:
        # For strategies we don't have predefined steps for, return None
        # (will trigger LLM-based recovery plan)
        return None
    
    return steps


async def _llm_generate_recovery(
    user_message: str,
    failed_task: Dict[str, Any],
    failure_analysis: FailureAnalysis,
) -> Optional[List[Dict[str, Any]]]:
    """Use LLM to generate a recovery plan"""
    
    prompt = f"""Create a recovery plan for this failed task:

User Request: {user_message}

Failed Task:
Type: {failed_task.get('task_type', 'unknown')}
Input: {json.dumps(failed_task.get('input_data', {}), indent=2)}

Failure Analysis:
Type: {failure_analysis.failure_type}
Cause: {failure_analysis.root_cause}
Suggested Strategies: {', '.join(failure_analysis.alternative_strategies)}

Create an alternative execution plan. Available tools:
- web_search: Search the internet
- web_scraper: Scrape a URL
- code_executor: Run Python code
- file_reader: Read files
- llm: AI reasoning

Output valid JSON with this structure:
{{
  "steps": [
    {{
      "id": 1,
      "task_type": "llm|tool|rag",
      "input_data": {{}},
      "depends_on": []
    }}
  ]
}}
"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": PLANNER_MODEL,
                    "prompt": prompt,
                    "system": "You are the Agent Brain creating recovery plans. Output valid JSON only.",
                    "stream": False,
                    "options": {"temperature": 0.3, "num_predict": 1024},
                }
            )
            
            if response.status_code == 200:
                result = response.json()
                raw_response = result.get("response", "")
                
                # Extract JSON
                json_match = re.search(r'\{[\s\S]*\}', raw_response)
                if json_match:
                    data = json.loads(json_match.group())
                    return data.get("steps", [])
    except Exception as e:
        print(f"⚠️ LLM recovery plan generation failed: {e}")
    
    return None


def evaluate_output_quality(
    task_type: str,
    output_data: Dict[str, Any],
    expected_keys: Optional[List[str]] = None,
) -> tuple[bool, float, Optional[str]]:
    """
    Evaluate if a task's output is of sufficient quality.
    
    Returns:
        (is_acceptable, quality_score, issue_description)
    """
    
    # Empty output check
    if not output_data:
        return (False, 0.0, "Empty output")
    
    # Check for explicit error status
    if output_data.get("status") == "error":
        return (False, 0.0, output_data.get("error", "Unknown error"))
    
    # Tool-specific quality checks
    if task_type == "tool" or output_data.get("tool_name"):
        tool_name = output_data.get("tool_name") or output_data.get("tool")
        
        if tool_name == "web_search":
            results = output_data.get("results", [])
            if not results or len(results) == 0:
                return (False, 0.2, "No search results found")
            if len(results) < 2:
                return (True, 0.6, "Limited search results")
            return (True, 0.9, None)
        
        elif tool_name == "web_scraper":
            content = output_data.get("content", "")
            if not content or len(content) < 50:
                return (False, 0.3, "Scraped content too short or empty")
            if len(content) < 200:
                return (True, 0.6, "Limited scraped content")
            return (True, 0.9, None)
        
        elif tool_name == "code_executor":
            if "error" in output_data:
                return (False, 0.1, f"Code execution error: {output_data.get('error')}")
            stdout = output_data.get("stdout", "")
            if stdout:
                return (True, 0.9, None)
            return (True, 0.7, "Code executed but no output")
    
    # LLM-specific quality checks
    elif task_type == "llm":
        text = output_data.get("text") or output_data.get("content") or ""
        if not text or len(text) < 10:
            return (False, 0.2, "LLM response too short")
        if len(text) < 50:
            return (True, 0.6, "LLM response somewhat brief")
        
        # Check for common failure patterns
        text_lower = text.lower()
        if any(phrase in text_lower for phrase in [
            "i don't know",
            "i cannot",
            "i'm unable",
            "i don't have",
            "no information",
            "cannot access",
        ]):
            return (True, 0.5, "LLM indicates limited knowledge")
        
        return (True, 0.9, None)
    
    # RAG quality checks
    elif task_type == "rag":
        documents = output_data.get("documents", [])
        if not documents or len(documents) == 0:
            return (False, 0.2, "No relevant documents found")
        if len(documents) < 2:
            return (True, 0.6, "Limited RAG results")
        return (True, 0.9, None)
    
    # Generic checks
    if expected_keys:
        missing = [k for k in expected_keys if k not in output_data]
        if missing:
            return (False, 0.4, f"Missing expected keys: {missing}")
    
    return (True, 0.7, None)
