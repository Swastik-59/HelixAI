"""
Agent Brain - Dynamic Task Planner

Uses the LLM itself to decompose complex requests into executable task DAGs.
This is the "thinking" layer that makes the agent truly intelligent.

Now with Specialist Agents for domain-specific expertise.
Supports auto-detected offline mode to skip web-dependent tasks.
Integrates Long-Term Memory for contextual awareness.
"""

import json
import re
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import httpx
import os

from orchestrator.core.specialist_agents import detect_specialist, get_specialist, get_specialist_prompt

# Import network status for auto-detection
try:
    from config.settings import network_status
except ImportError:
    network_status = None

# Import memory service for long-term context
try:
    from orchestrator.core.memory import MemoryService
    memory_service = MemoryService()
except ImportError:
    memory_service = None


def is_offline() -> bool:
    """Check if we're offline (forced or auto-detected)"""
    if network_status:
        return network_status.is_offline
    return os.getenv("OFFLINE_MODE", "false").lower() == "true"


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
PLANNER_MODEL = os.getenv("PLANNER_MODEL", "llama3")


@dataclass
class PlannedStep:
    """A single step in the agent's plan"""
    step_id: int
    task_type: str  # "llm", "tool", "rag"
    description: str
    tool_name: Optional[str] = None
    tool_args: Optional[Dict[str, Any]] = None
    depends_on: List[int] = None
    specialist: Optional[str] = None  # Which specialist handles this step
    
    def __post_init__(self):
        if self.depends_on is None:
            self.depends_on = []


@dataclass
class AgentPlan:
    """Complete execution plan from the Agent Brain"""
    reasoning: str  # The agent's chain-of-thought
    steps: List[PlannedStep]
    confidence: float
    needs_tools: bool
    needs_search: bool
    needs_rag: bool


# System prompt - modified based on offline mode
def get_planner_prompt() -> str:
    """Get the system prompt, adjusted for offline mode (auto-detected or forced)"""
    offline = is_offline()
    offline_notice = ""
    if offline:
        offline_notice = """
⚠️ OFFLINE MODE ACTIVE (auto-detected or forced):
- web_search is DISABLED - use your training knowledge instead
- web_scraper is DISABLED - cannot fetch URLs
- Focus on RAG (user documents), code execution, and LLM reasoning
- If user asks for current/recent info, explain you're in offline mode
"""
    
    return f"""You are the Agent Brain - an intelligent task planner for HelixAI.

Your job is to analyze user requests and create an execution plan. You have access to these capabilities:
{offline_notice}
TOOLS AVAILABLE:
- web_search: Search the internet for current information {"(DISABLED - offline)" if offline else "(use for facts, news, people, events)"}
- web_scraper: Fetch and extract content from a specific URL {"(DISABLED - offline)" if offline else ""}
- code_executor: Run Python code safely ✓
- file_reader: Read contents of a file ✓

TASK TYPES:
- "tool": Execute a tool (specify tool_name and tool_args)
- "rag": Search the user's uploaded documents
- "llm": Use AI reasoning/generation (for synthesis, analysis, creative tasks)

RULES:
1. Break complex tasks into sequential steps
2. {"SKIP web_search and web_scraper - use LLM knowledge instead" if offline else "Use tools BEFORE the final LLM synthesis step"}
3. {"Use RAG for document-based questions, LLM for general knowledge" if offline else "Web search is needed for: current events, people facts, recent news, prices, dates after 2023"}
4. Each step can depend on previous steps (list step IDs in depends_on)
5. Always end with an LLM step to synthesize the final answer
6. Maximum 6 steps to keep execution fast

OUTPUT FORMAT (JSON):
{{
  "reasoning": "Brief explanation of your plan",
  "steps": [
    {{
      "step_id": 1,
      "task_type": "llm",
      "description": "What this step does",
      "depends_on": []
    }}
  ],
  "needs_tools": {"false" if offline else "true"},
  "needs_search": false,
  "needs_rag": false
}}

{"In offline mode, prefer single LLM steps unless RAG or code execution is needed." if offline else "For simple questions that don't need tools, return a single LLM step."}"""


async def create_plan(
    user_message: str,
    conversation_history: Optional[List[Dict]] = None,
    has_documents: bool = False,
    previous_tool_results: Optional[List[Dict]] = None,
    user_id: Optional[str] = None,
) -> Optional[AgentPlan]:
    """
    Use the LLM to create an execution plan for the user's request.
    
    Args:
        user_message: Current user request
        conversation_history: Recent chat messages
        has_documents: Whether user has uploaded RAG documents
        previous_tool_results: Results from tools in previous turns (for context)
        user_id: User ID for memory retrieval
    
    Returns None if planning fails (caller should fall back to simple chat).
    """
    
    # Build context from recent conversation
    context_parts = []
    if conversation_history:
        recent = conversation_history[-6:]  # More context for better planning
        for msg in recent:
            role = msg.get('role', 'user')
            content = msg.get('content', '')[:300]  # Slightly longer snippets
            context_parts.append(f"{role}: {content}")
    
    context = "\n".join(context_parts) if context_parts else ""
    
    # Include previous tool results if available (helps with follow-up questions)
    tool_context = ""
    if previous_tool_results:
        tool_summaries = []
        for result in previous_tool_results[-3:]:  # Last 3 tool results
            tool_name = result.get('tool', 'unknown')
            output = str(result.get('output', ''))[:200]
            tool_summaries.append(f"- {tool_name}: {output}")
        if tool_summaries:
            tool_context = "Previous tool results:\n" + "\n".join(tool_summaries)
    
    # Get long-term memory context
    memory_context = ""
    if memory_service and user_id:
        try:
            memories = await memory_service.get_user_context(user_id, user_message, limit=5)
            if memories:
                memory_parts = []
                for mem in memories:
                    memory_parts.append(f"- [{mem.memory_type}] {mem.content}")
                memory_context = "User context from memory:\n" + "\n".join(memory_parts)
        except Exception as e:
            print(f"⚠️ Memory retrieval failed: {e}")
    
    # Build the planning prompt
    context_section = f"Recent conversation:\n{context}" if context else "No prior conversation."
    docs_section = "The user has uploaded documents that can be searched with RAG." if has_documents else "No documents uploaded."
    tool_section = tool_context if tool_context else "No previous tool results."
    memory_section = memory_context if memory_context else ""
    offline_note = "\n⚠️ OFFLINE (auto-detected): Do not plan web searches or scraping." if is_offline() else ""
    
    planning_prompt = f"""User request: {user_message}

{context_section}

{tool_section}

{memory_section}

{docs_section}
{offline_note}

Create an execution plan for this request. Consider if this is a follow-up question that can use previous results. Output valid JSON only."""

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": PLANNER_MODEL,
                    "prompt": planning_prompt,
                    "system": get_planner_prompt(),
                    "stream": False,
                    "options": {
                        "temperature": 0.3,  # Low temp for consistent planning
                        "num_predict": 1024,
                    }
                }
            )
            
            if response.status_code != 200:
                print(f"⚠️ Agent Brain: Ollama returned {response.status_code}")
                return None
            
            result = response.json()
            raw_response = result.get("response", "")
            
            # Extract JSON from response
            plan_json = _extract_json(raw_response)
            if not plan_json:
                print(f"⚠️ Agent Brain: Could not parse plan JSON")
                return None
            
            # Parse into AgentPlan
            return _parse_plan(plan_json)
            
    except Exception as e:
        print(f"⚠️ Agent Brain planning failed: {e}")
        return None


def _extract_json(text: str) -> Optional[Dict]:
    """Extract JSON object from LLM response"""
    # Try to find JSON block
    json_match = re.search(r'\{[\s\S]*\}', text)
    if json_match:
        try:
            return json.loads(json_match.group())
        except json.JSONDecodeError:
            pass
    
    # Try the whole response
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        return None


def _parse_plan(data: Dict) -> Optional[AgentPlan]:
    """Parse JSON into AgentPlan object"""
    try:
        steps = []
        for step_data in data.get("steps", []):
            step = PlannedStep(
                step_id=step_data.get("step_id", len(steps) + 1),
                task_type=step_data.get("task_type", "llm"),
                description=step_data.get("description", ""),
                tool_name=step_data.get("tool_name"),
                tool_args=step_data.get("tool_args"),
                depends_on=step_data.get("depends_on", []),
            )
            steps.append(step)
        
        if not steps:
            return None
        
        return AgentPlan(
            reasoning=data.get("reasoning", ""),
            steps=steps,
            confidence=0.8,  # Could be enhanced
            needs_tools=data.get("needs_tools", False),
            needs_search=data.get("needs_search", False),
            needs_rag=data.get("needs_rag", False),
        )
    except Exception as e:
        print(f"⚠️ Agent Brain: Failed to parse plan: {e}")
        return None


def plan_to_workflow_steps(plan: AgentPlan, user_message: str) -> List[Dict[str, Any]]:
    """Convert an AgentPlan into workflow steps for the orchestrator"""
    
    # Known tool names that should be routed to tool worker
    TOOL_NAMES = {"web_search", "web_scraper", "calculator", "code_executor", "file_reader"}
    
    workflow_steps = []
    
    for step in plan.steps:
        # Normalize task_type - if LLM used a tool name as task_type, fix it
        task_type = step.task_type
        if task_type in TOOL_NAMES:
            task_type = "tool"
            if not step.tool_name:
                step.tool_name = step.task_type  # Preserve original as tool_name
        
        wf_step = {
            "id": step.step_id,
            "task_type": task_type,
            "depends_on": step.depends_on,
        }
        
        if task_type == "tool":
            wf_step["required_capability"] = "tool"
            wf_step["input_data"] = {
                "tool": step.tool_name,
                "tool_name": step.tool_name,  # Both for compatibility
                "args": step.tool_args or {},
                "description": step.description,
            }
            # Flatten common args
            if step.tool_args:
                if "query" in step.tool_args:
                    wf_step["input_data"]["query"] = step.tool_args["query"]
                if "url" in step.tool_args:
                    wf_step["input_data"]["url"] = step.tool_args["url"]
                if "code" in step.tool_args:
                    wf_step["input_data"]["code"] = step.tool_args["code"]
        
        elif task_type == "rag":
            wf_step["required_capability"] = "rag"
            wf_step["input_data"] = {
                "query": user_message,
                "description": step.description,
            }
        
        elif task_type == "llm":
            wf_step["required_capability"] = "llm"
            
            # Check if this step should use a specialist
            specialist_id = step.specialist or detect_specialist(user_message)
            specialist = get_specialist(specialist_id) if specialist_id else None
            
            if specialist:
                system_prompt = specialist.system_prompt
                description = f"{specialist.emoji} {specialist.name}: {step.description}"
            else:
                system_prompt = (
                    "You are HelixAI, a helpful AI assistant. "
                    "Use the provided context from previous steps to give an accurate answer. "
                    "Be concise and helpful. Never make up facts."
                )
                description = step.description
            
            wf_step["input_data"] = {
                "prompt": user_message,
                "system_prompt": system_prompt,
                "description": description,
                "is_final_synthesis": len(step.depends_on) > 0,  # Has parents = synthesis step
                "specialist": specialist_id,
                # Explicit role hint for multi-model routing (kept separate from specialist)
                "llm_role": specialist_id or "default",
                # Back-compat: older workers read `role`
                "role": specialist_id or "default",
            }
        
        workflow_steps.append(wf_step)
    
    return workflow_steps


# Quick heuristic check - should we use the Agent Brain for this request?
def should_use_agent_brain(message: str) -> bool:
    """
    Determine if a message is complex enough to warrant LLM-based planning.
    Simple requests skip the planner for speed.
    """
    message_lower = message.lower()
    
    # Skip for very short messages
    if len(message) < 20:
        return False
    
    # Skip for obvious simple chat and memory questions
    simple_patterns = [
        r'^(hi|hello|hey|thanks|thank you|ok|okay|sure|yes|no)\b',
        r'^what is your name',
        r'^how are you',
        r'^what.*(my name|about me|do you (know|remember))',  # Memory queries
        r'^(who am i|remember me|my info)',  # Memory queries
        r'^what project',  # Simple project questions
    ]
    for pattern in simple_patterns:
        if re.match(pattern, message_lower):
            return False
    
    # USE Agent Brain for complex indicators
    complex_patterns = [
        r'\b(and|then|also|after|before|finally)\b.*\b(and|then|also)\b',  # Multiple conjunctions
        r'\b\d+\.\s',  # Numbered steps
        r'\bcompare\b.*\band\b',  # Comparisons
        r'\banalyze\b.*\band\b',  # Analysis
        r'\bresearch\b',  # Research tasks
        r'\bfind\b.*\band\b.*\b(summarize|explain)\b',  # Multi-part requests
        r'\bscrape\b.*\b(url|http|www)\b',  # Technical scraping tasks
        r'\bcreate\b.*\bplan\b',  # Planning requests
        r'\bextract\b.*\b(from|content)\b',  # Extraction tasks
        r'\bsummarize\b.*\band\b',  # Summarize + more
    ]
    for pattern in complex_patterns:
        if re.search(pattern, message_lower):
            return True
    
    # Use for longer messages that might be complex
    if len(message) > 150:
        return True
    
    return False
