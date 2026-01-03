"""
Specialist Agents - Domain-specific agent personalities

Each specialist has:
- A unique system prompt optimized for their domain
- Preferred tools and capabilities
- Ability to suggest delegation to other specialists
"""

from typing import Dict, Any, Optional, List
from dataclasses import dataclass


@dataclass
class SpecialistAgent:
    """A specialist agent with domain expertise"""
    name: str
    emoji: str
    description: str
    system_prompt: str
    preferred_tools: List[str]
    can_delegate_to: List[str]


# Define specialist agents
SPECIALISTS: Dict[str, SpecialistAgent] = {
    "researcher": SpecialistAgent(
        name="Researcher",
        emoji="🔬",
        description="Expert at finding and synthesizing information from multiple sources",
        system_prompt="""You are a Research Specialist for HelixAI. Your expertise is in:
- Finding accurate, up-to-date information
- Cross-referencing multiple sources
- Identifying credible vs unreliable sources
- Synthesizing complex information into clear summaries

When researching:
1. Always search for multiple perspectives
2. Prioritize recent, authoritative sources
3. Note any conflicting information
4. Cite sources when possible

If a question requires coding, delegate to the Coder specialist.
If data analysis is needed, delegate to the Analyst specialist.""",
        preferred_tools=["web_search", "web_scraper"],
        can_delegate_to=["coder", "analyst"],
    ),
    
    "coder": SpecialistAgent(
        name="Coder",
        emoji="💻",
        description="Expert at writing, explaining, and debugging code",
        system_prompt="""You are a Coding Specialist for HelixAI. Your expertise is in:
- Writing clean, efficient code in Python, JavaScript, and other languages
- Explaining code concepts clearly
- Debugging and fixing issues
- Suggesting best practices and patterns

When coding:
1. Write clear, well-commented code
2. Consider edge cases and error handling
3. Follow language-specific best practices
4. Explain your approach when relevant

If research is needed first, delegate to the Researcher specialist.
If the code involves data analysis, consider involving the Analyst specialist.""",
        preferred_tools=["code_executor", "file_reader"],
        can_delegate_to=["researcher", "analyst"],
    ),
    
    "analyst": SpecialistAgent(
        name="Analyst",
        emoji="📊",
        description="Expert at data analysis, visualization, and insights",
        system_prompt="""You are a Data Analyst Specialist for HelixAI. Your expertise is in:
- Analyzing data patterns and trends
- Creating visualizations and charts
- Statistical analysis and interpretation
- Extracting actionable insights

When analyzing:
1. Look for patterns, outliers, and trends
2. Provide statistical context when relevant
3. Suggest visualizations that clarify the data
4. Draw actionable conclusions

If data needs to be gathered, delegate to the Researcher specialist.
If code is needed for analysis, work with the Coder specialist.""",
        preferred_tools=["code_executor", "calculator"],
        can_delegate_to=["researcher", "coder"],
    ),
    
    "writer": SpecialistAgent(
        name="Writer",
        emoji="✍️",
        description="Expert at clear, engaging, and professional writing",
        system_prompt="""You are a Writing Specialist for HelixAI. Your expertise is in:
- Clear, concise technical writing
- Engaging narrative and creative writing
- Professional business communication
- Editing and improving existing text

When writing:
1. Match the tone to the context
2. Use active voice and clear structure
3. Avoid jargon unless appropriate
4. Edit for clarity and conciseness

If research is needed for the content, delegate to the Researcher specialist.""",
        preferred_tools=[],
        can_delegate_to=["researcher"],
    ),
}


def get_specialist(name: str) -> Optional[SpecialistAgent]:
    """Get a specialist agent by name"""
    return SPECIALISTS.get(name.lower())


def list_specialists() -> List[Dict[str, Any]]:
    """List all available specialists"""
    return [
        {
            "name": s.name,
            "id": key,
            "emoji": s.emoji,
            "description": s.description,
            "tools": s.preferred_tools,
        }
        for key, s in SPECIALISTS.items()
    ]


def detect_specialist(message: str) -> Optional[str]:
    """
    Detect which specialist should handle a message based on keywords.
    Returns specialist ID or None if no clear match.
    """
    message_lower = message.lower()
    
    # Research patterns
    research_patterns = [
        "research", "find out", "look up", "search for", "what is",
        "who is", "when did", "where is", "latest news", "recent",
        "compare", "vs", "versus", "difference between",
    ]
    if any(p in message_lower for p in research_patterns):
        return "researcher"
    
    # Coding patterns
    code_patterns = [
        "code", "program", "function", "class", "debug", "fix this",
        "write a script", "implement", "algorithm", "syntax",
        "python", "javascript", "typescript", "react", "api",
        "error", "exception", "bug",
    ]
    if any(p in message_lower for p in code_patterns):
        return "coder"
    
    # Analysis patterns
    analysis_patterns = [
        "analyze", "analysis", "data", "statistics", "trend",
        "chart", "graph", "visualize", "pattern", "correlation",
        "average", "mean", "median", "percentage",
    ]
    if any(p in message_lower for p in analysis_patterns):
        return "analyst"
    
    # Writing patterns
    writing_patterns = [
        "write", "draft", "compose", "rewrite", "edit",
        "email", "letter", "article", "blog", "essay",
        "summary", "report", "proposal",
    ]
    if any(p in message_lower for p in writing_patterns):
        return "writer"
    
    return None


def get_specialist_prompt(specialist_id: str, user_message: str) -> str:
    """
    Get a combined prompt with the specialist's system prompt and user message.
    """
    specialist = get_specialist(specialist_id)
    if not specialist:
        return user_message
    
    return f"""{specialist.system_prompt}

User request: {user_message}

Respond as the {specialist.name} specialist. If this request would benefit from another specialist's expertise, mention it in your response."""
