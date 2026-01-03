"""
Automatic Workflow Builder

Takes a classified intent and automatically constructs the appropriate DAG.
Users never see this - it's pure backend automation.
"""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from uuid import uuid4
import json
import re

from orchestrator.core.intent import ClassifiedIntent, IntentType


def _llm_role_for_intent(intent_type: IntentType) -> str:
    """Map high-level intent to a multi-model LLM role."""
    if intent_type == IntentType.SUMMARIZE:
        return "writer"
    if intent_type == IntentType.RESEARCH:
        return "researcher"
    if intent_type == IntentType.RAG_QUERY:
        return "researcher"
    if intent_type == IntentType.CODE_EXECUTE:
        return "coder"
    if intent_type == IntentType.FILE_ANALYZE:
        return "analyst"
    if intent_type == IntentType.MULTI_STEP:
        return "planner"
    return "default"


@dataclass
class TaskSpec:
    """Specification for a task in the auto-generated workflow"""
    id: int
    task_type: str
    capability: str
    input_data: Dict[str, Any]
    depends_on: List[int]
    name: str


@dataclass 
class WorkflowSpec:
    """Complete workflow specification ready for creation"""
    name: str
    steps: List[Dict[str, Any]]
    metadata: Dict[str, Any]


def build_workflow_from_intent(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """
    Automatically build a workflow DAG based on the classified intent.
    
    This is the core automation - users send a message, and we figure out
    what tasks are needed and how they depend on each other.
    
    If rag_context is provided, it will be included in the prompts.
    """
    
    # Select the appropriate builder based on intent
    builders = {
        IntentType.SIMPLE_CHAT: _build_simple_chat,
        IntentType.SUMMARIZE: _build_summarize_workflow,
        IntentType.RESEARCH: _build_research_workflow,
        IntentType.RAG_QUERY: _build_rag_workflow,
        IntentType.CODE_EXECUTE: _build_code_workflow,
        IntentType.TOOL_USE: _build_tool_workflow,
        IntentType.MULTI_STEP: _build_multi_step_workflow,
        IntentType.FILE_ANALYZE: _build_file_analysis_workflow,
        IntentType.FILE_CREATE: _build_file_create_workflow,
        IntentType.SHELL_COMMAND: _build_shell_command_workflow,
        IntentType.VISION_ANALYZE: _build_vision_analysis_workflow,
        IntentType.MULTI_MODEL_DISCUSS: _build_discussion_workflow,
    }
    
    builder = builders.get(intent.intent_type, _build_simple_chat)
    
    return builder(
        intent=intent,
        user_message=user_message,
        attachments=attachments,
        conversation_history=conversation_history,
        rag_context=rag_context,
    )


def _build_simple_chat(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Simple single-step LLM response"""
    
    # Build context from history - keep last 10 messages for better understanding
    context = ""
    messages_history = []
    if conversation_history:
        for msg in conversation_history[-10:]:
            if msg.get('role') in ['user', 'assistant']:
                messages_history.append({
                    'role': msg['role'],
                    'content': msg['content']
                })
        context = "\n".join([
            f"{msg['role']}: {msg['content']}" 
            for msg in messages_history
        ])
    
    # Build system prompt - include RAG context if available
    system_prompt = "You are HelixAI, a helpful AI assistant. Be concise, helpful, and accurate. Never hallucinate or make up information. If you don't know something, say so."
    
    if rag_context:
        system_prompt += "\n\nYou have access to the following relevant context from uploaded documents. Use this information to answer questions when relevant. If the user asks about that content, ground your answer strictly on it:\n\n" + rag_context
    
    steps = [
        {
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "context": context,
                "rag_context": rag_context,
                "messages_history": messages_history,
                "system_prompt": system_prompt,
                "llm_role": _llm_role_for_intent(intent.intent_type),
                "role": _llm_role_for_intent(intent.intent_type),
            },
            "depends_on": [],
        }
    ]
    
    return WorkflowSpec(
        name=f"Chat: {user_message[:50]}...",
        steps=steps,
        metadata={"intent": intent.intent_type.value, "user_message": user_message, "has_rag_context": bool(rag_context)},
    )


def _build_summarize_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Summarization workflow - optionally reads files first"""
    
    steps = []
    current_id = 1
    
    # If there are file references or attachments, read them first
    if attachments or intent.entities.get("files"):
        files = intent.entities.get("files", [])
        if attachments:
            files.extend([a.get("path", "") for a in attachments])
        
        for file_path in files[:3]:  # Limit to 3 files
            steps.append({
                "id": current_id,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "file_reader",
                    "args": {"file_path": file_path},
                },
                "depends_on": [],
            })
            current_id += 1
    
    # If URLs provided, scrape them
    if intent.entities.get("urls"):
        for url in intent.entities["urls"][:2]:  # Limit to 2 URLs
            steps.append({
                "id": current_id,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "web_scraper",
                    "args": {"url": url},
                },
                "depends_on": [],
            })
            current_id += 1
    
    # Final summarization step depends on all previous
    parent_ids = [s["id"] for s in steps] if steps else []
    
    steps.append({
        "id": current_id,
        "task_type": "llm",
        "required_capability": "llm",
        "input_data": {
            "prompt": f"Summarize the following content. User request: {user_message}",
            "system_prompt": "You are a summarization expert. Create clear, concise summaries that capture the key points.",
            "llm_role": "writer",
            "role": "writer",
        },
        "depends_on": parent_ids,
    })
    
    return WorkflowSpec(
        name=f"Summarize: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "summarize", "user_message": user_message},
    )


def _build_research_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Research workflow - web search + synthesis"""
    
    # Build search query - include context from conversation for pronoun resolution
    search_query = user_message
    
    # If message has pronouns and we have conversation history, expand the query
    pronoun_patterns = [r'\bhis\b', r'\bher\b', r'\btheir\b', r'\bthem\b', r'\bhe\b', r'\bshe\b', r'\bit\b']
    has_pronouns = any(re.search(p, user_message.lower()) for p in pronoun_patterns)
    
    if has_pronouns and conversation_history:
        # Find the subject from recent conversation
        recent_context = []
        for msg in conversation_history[-4:]:
            content = msg.get('content', '')
            if msg.get('role') == 'user':
                recent_context.append(content)
        
        # Extract proper nouns (names) from context
        name_pattern = r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b'
        names_found = []
        for ctx in recent_context:
            names_found.extend(re.findall(name_pattern, ctx))
        
        if names_found:
            # Use the most recent name mentioned
            subject = names_found[-1]
            # Replace pronouns with the actual subject
            expanded_query = user_message
            expanded_query = re.sub(r'\bhis\b', f"{subject}'s", expanded_query, flags=re.IGNORECASE)
            expanded_query = re.sub(r'\bher\b', f"{subject}'s", expanded_query, flags=re.IGNORECASE)
            expanded_query = re.sub(r'\bhe\b', subject, expanded_query, flags=re.IGNORECASE)
            expanded_query = re.sub(r'\bshe\b', subject, expanded_query, flags=re.IGNORECASE)
            search_query = expanded_query
            print(f"🔍 Expanded search query: '{user_message}' → '{search_query}'")
    
    steps = [
        # Step 1: Web search
        {
            "id": 1,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_search",
                "query": search_query,
            },
            "depends_on": [],
        },
        # Step 2: Synthesize results with LLM
        {
            "id": 2,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Based on the search results, answer: {user_message}",
                "system_prompt": "You are a research assistant. Synthesize information from search results into a clear answer. Cite sources when possible. If the search results don't contain relevant information, say so.",
                "llm_role": "researcher",
                "role": "researcher",
            },
            "depends_on": [1],
        },
    ]
    
    return WorkflowSpec(
        name=f"Research: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "research", "user_message": user_message, "search_query": search_query},
    )


def _build_rag_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """RAG workflow - search knowledge base + generate"""
    
    steps = [
        # Step 1: Vector search in knowledge base
        {
            "id": 1,
            "task_type": "rag",
            "required_capability": "rag",
            "input_data": {
                "operation": "search",
                "query": user_message,
                "top_k": 5,
            },
            "depends_on": [],
        },
        # Step 2: Generate response with retrieved context
        {
            "id": 2,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "You are an AI assistant with access to a knowledge base. Use the provided context to answer questions accurately. If the context doesn't contain relevant information, say so.",
                "llm_role": "researcher",
                "role": "researcher",
            },
            "depends_on": [1],
        },
    ]
    
    return WorkflowSpec(
        name=f"RAG Query: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "rag_query", "user_message": user_message},
    )


def _build_code_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Code execution workflow - generates, executes, and optionally saves code"""
    import re
    
    # Check if user wants to save to a file
    file_patterns = [
        r'save\s+(?:it\s+)?to\s+["\']?([a-zA-Z0-9_\-]+\.py)["\']?',
        r'["\']([a-zA-Z0-9_\-]+\.py)["\']',
        r'(\w+\.py)\b',
    ]
    
    filename = None
    for pattern in file_patterns:
        match = re.search(pattern, user_message, re.IGNORECASE)
        if match:
            filename = match.group(1)
            break
    
    steps = [
        # Step 1: Generate code
        {
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Generate Python code to: {user_message}\n\nReturn ONLY the code, no explanations or markdown formatting.",
                "system_prompt": "You are a Python code generator. Output only valid, executable Python code. Do not include markdown code blocks or explanations.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [],
        },
        # Step 2: Execute the code
        {
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "code_executor",
                "args": {"language": "python"},
                "extract_code_from_parent": True,
            },
            "depends_on": [1],
        },
    ]
    
    step_id = 3
    
    # Step 3 (optional): Save to file if requested
    if filename:
        steps.append({
            "id": step_id,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "file_writer",
                "args": {"path": filename, "mode": "write"},
                "extract_content_from_parent": True,
                "use_parent_id": 1,  # Get content from code generation, not execution
            },
            "depends_on": [1],  # Depends on code generation
        })
        step_id += 1
    
    # Final step: Explain results
    steps.append({
        "id": step_id,
        "task_type": "llm",
        "required_capability": "llm",
        "input_data": {
            "prompt": f"Explain the code execution results for: {user_message}" + (f"\n\nAlso confirm the code was saved to '{filename}'." if filename else ""),
            "system_prompt": "Explain the code output in a clear, user-friendly way." + (" Mention the file was saved and can be downloaded." if filename else ""),
            "llm_role": "coder",
            "role": "coder",
        },
        "depends_on": [s["id"] for s in steps if s["id"] != step_id],
    })
    
    return WorkflowSpec(
        name=f"Code: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "code_execute", "user_message": user_message, "save_to": filename},
    )


def _build_tool_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Tool use workflow - calculator, converter, training data extraction, etc"""
    import re
    
    message_lower = user_message.lower()
    urls = intent.entities.get("urls", [])
    
    # Check for weather request
    is_weather_request = any(pattern in message_lower for pattern in [
        'weather', 'temperature', 'forecast', 'how hot', 'how cold',
        'rain', 'sunny', 'climate'
    ])
    
    # Check for GitHub request
    is_github_request = any(pattern in message_lower for pattern in [
        'github', 'gh repo', 'repository info', 'github.com', 'git repo'
    ])
    
    # Check for training data extraction request
    is_training_data_request = any(pattern in message_lower for pattern in [
        'training data', 'fine-tun', 'finetun', 'fine tun',
        'alpaca format', 'sharegpt', 'jsonl format',
        'dataset from', 'create dataset', 'extract for llm'
    ])
    
    # Handle weather requests first
    if is_weather_request:
        # Extract location from message
        # Try patterns like "weather in London", "weather at Paris", "weather for NYC"
        # More specific patterns - avoid common words like "is", "the", "a"
        location_patterns = [
            r'weather\s+(?:in|at|for)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)',  # Capitalized location
            r'weather\s+(?:in|at|for|is)\s+([a-z]+(?:\s+[a-z]+)*)\s+(?:now|today|currently)',  # location followed by time word
            r'(?:in|at|for|is)\s+([a-z]+(?:\s+[a-z]+)*)\s+(?:weather|temperature)',  # location before weather word
            r'weather\s+(?:in|at|for|is)\s+(\w+)',  # Any word after preposition (fallback)
        ]
        
        location = None
        for pattern in location_patterns:
            match = re.search(pattern, user_message, re.IGNORECASE)  # Check original case first
            if match:
                candidate = match.group(1).strip()
                # Filter out common stop words
                if candidate.lower() not in ['is', 'the', 'a', 'an', 'now', 'today', 'currently']:
                    location = candidate
                    break
        
        if not location:
            # Default to asking user or use a default
            location = "London"  # fallback
        
        steps = [
            {
                "id": 1,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "weather_tool",
                    "args": {"location": location},
                },
                "depends_on": [],
            },
            {
                "id": 2,
                "task_type": "llm",
                "required_capability": "llm",
                "input_data": {
                    "prompt": f"Based on the weather data provided, answer this question naturally: {user_message}",
                    "system_prompt": "You are a helpful weather assistant. Present weather information in a friendly, easy-to-understand way. Include temperature, conditions, and any relevant details.",
                    "llm_role": "writer",
                    "role": "writer",
                },
                "depends_on": [1],
            },
        ]
        
        return WorkflowSpec(
            name=f"Weather: {location}",
            steps=steps,
            metadata={"intent": "weather_lookup", "location": location, "user_message": user_message},
        )
    
    # Handle GitHub requests
    if is_github_request:
        # Extract GitHub info from message
        import re
        
        # Try to extract owner/repo from URL or text
        github_url_pattern = r'github\.com/([\w-]+)/([\w-]+)'
        url_match = re.search(github_url_pattern, user_message, re.IGNORECASE)
        
        if url_match:
            owner = url_match.group(1)
            repo = url_match.group(2)
            query_type = "repo"
        else:
            # Try to extract from patterns like "github repo owner/repo" or "user:username"
            repo_pattern = r'(?:repo(?:sitory)?|github)\s+([\w-]+)/([\w-]+)'
            user_pattern = r'(?:user|profile)\s+([\w-]+)'
            
            repo_match = re.search(repo_pattern, user_message, re.IGNORECASE)
            user_match = re.search(user_pattern, user_message, re.IGNORECASE)
            
            if repo_match:
                owner = repo_match.group(1)
                repo = repo_match.group(2)
                query_type = "repo"
            elif user_match:
                username = user_match.group(1)
                owner = None
                repo = None
                query_type = "user"
            else:
                # Default: assume they want repo info, extract words after "github"
                words_after = re.search(r'github\s+([\w-]+)(?:/([\w-]+))?', message_lower)
                if words_after:
                    owner = words_after.group(1)
                    repo = words_after.group(2) if words_after.group(2) else owner
                    query_type = "repo"
                else:
                    owner = "octocat"
                    repo = "hello-world"
                    query_type = "repo"
        
        # Build tool parameters based on query type
        if query_type == "repo":
            tool_params = {"query_type": "repo", "owner": owner, "repo": repo}
            name = f"GitHub Repo: {owner}/{repo}"
        else:
            tool_params = {"query_type": "user", "username": username}
            name = f"GitHub User: {username}"
        
        steps = [
            {
                "id": 1,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "github_integration",
                    "args": tool_params,
                },
                "depends_on": [],
            },
            {
                "id": 2,
                "task_type": "llm",
                "required_capability": "llm",
                "input_data": {
                    "prompt": f"Based on the GitHub data provided, answer this question naturally: {user_message}",
                    "system_prompt": "You are a helpful GitHub assistant. Present repository and user information in a friendly, easy-to-understand way. Include stars, forks, languages, and other relevant details.",
                    "llm_role": "writer",
                    "role": "writer",
                },
                "depends_on": [1],
            },
        ]
        
        return WorkflowSpec(
            name=name,
            steps=steps,
            metadata={"intent": "github_lookup", "query_type": query_type, "user_message": user_message},
        )
    
    if is_training_data_request and urls:
        # Determine format from user message
        output_format = "alpaca"  # default
        if "sharegpt" in message_lower:
            output_format = "sharegpt"
        elif "jsonl" in message_lower or "raw" in message_lower:
            output_format = "jsonl"
        
        steps = [
            {
                "id": 1,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "extract_training_data",
                    "urls": urls,
                    "output_format": output_format,
                    "include_qa_pairs": True,
                    "include_instructions": True,
                },
                "depends_on": [],
            },
            {
                "id": 2,
                "task_type": "llm",
                "required_capability": "llm",
                "input_data": {
                    "prompt": f"Training data extraction complete. Summarize what was extracted and provide usage instructions. Original request: {user_message}",
                    "system_prompt": "You are a helpful AI training assistant. Summarize the training data extraction results and provide clear instructions on how to use the generated dataset.",
                    "llm_role": "writer",
                    "role": "writer",
                },
                "depends_on": [1],
            },
        ]
        
        return WorkflowSpec(
            name=f"Training Data: {len(urls)} URL(s)",
            steps=steps,
            metadata={"intent": "training_data_extraction", "user_message": user_message, "format": output_format},
        )
    
    # Check for math expressions - LLM handles math directly now (calculator tool removed)
    # Just route to LLM for computation
    steps = [
        {
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "system_prompt": "You are a helpful assistant. You can perform calculations, answer questions, and help with various tasks. Show your work when doing math.",
                "llm_role": _llm_role_for_intent(intent.intent_type),
                "role": _llm_role_for_intent(intent.intent_type),
            },
            "depends_on": [],
        },
    ]
    
    return WorkflowSpec(
        name=f"Tool: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "tool_use", "user_message": user_message},
    )


def _build_multi_step_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Complex multi-step reasoning workflow with actual tool execution"""
    import re
    
    steps = []
    current_id = 1
    message_lower = user_message.lower()
    
    # Detect what tools are needed based on keywords
    needs_search = any(kw in message_lower for kw in ['search', 'find', 'look up', 'reddit', 'google', 'research'])
    needs_scrape = any(kw in message_lower for kw in ['scrape', 'website', 'menu', 'official', 'reviews'])
    needs_code = any(kw in message_lower for kw in ['python', 'script', 'calculate', 'code', 'compute', 'program'])
    needs_download = any(kw in message_lower for kw in ['download', 'save', 'file', 'export'])
    
    # Extract URLs if present
    urls = intent.entities.get("urls", [])
    
    # Step 1: Web search if needed
    search_step_id = None
    if needs_search:
        steps.append({
            "id": current_id,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "web_search",
                "args": {"query": user_message, "num_results": 8},
            },
            "depends_on": [],
        })
        search_step_id = current_id
        current_id += 1
    
    # Step 2: Web scrape if needed (depends on search to get URLs, or use provided URLs)
    scrape_step_id = None
    if needs_scrape:
        if urls:
            # Scrape provided URLs
            for url in urls[:2]:
                steps.append({
                    "id": current_id,
                    "task_type": "tool",
                    "required_capability": "tool",
                    "input_data": {
                        "tool": "web_scraper",
                        "args": {"url": url},
                    },
                    "depends_on": [search_step_id] if search_step_id else [],
                })
                scrape_step_id = current_id
                current_id += 1
        else:
            # Will scrape based on search results - LLM will pick URL
            steps.append({
                "id": current_id,
                "task_type": "llm",
                "required_capability": "llm",
                "input_data": {
                    "prompt": "From the search results, identify the best URL to scrape for detailed information (like a restaurant's official website). Return ONLY the URL, nothing else.",
                    "system_prompt": "Extract the most relevant URL from search results. Return only the URL.",
                    "llm_role": "researcher",
                    "role": "researcher",
                },
                "depends_on": [search_step_id] if search_step_id else [],
            })
            url_picker_id = current_id
            current_id += 1
            
            # Then scrape that URL
            steps.append({
                "id": current_id,
                "task_type": "tool",
                "required_capability": "tool",
                "input_data": {
                    "tool": "web_scraper",
                    "args": {},  # URL will come from parent output
                },
                "depends_on": [url_picker_id],
            })
            scrape_step_id = current_id
            current_id += 1
    
    # Step 3: Code execution if needed
    code_step_id = None
    if needs_code:
        # First generate the code
        steps.append({
            "id": current_id,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Write a Python script for this part of the request: {user_message}\n\nReturn ONLY executable Python code, no markdown or explanations.",
                "system_prompt": "You are a Python code generator. Output only valid, executable Python code without markdown formatting.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [],
        })
        code_gen_id = current_id
        current_id += 1
        
        # Then execute it
        steps.append({
            "id": current_id,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "code_executor",
                "args": {"language": "python"},
            },
            "depends_on": [code_gen_id],
        })
        code_step_id = current_id
        current_id += 1
    
    # Final step: Synthesize everything with LLM
    all_previous = [s["id"] for s in steps]
    steps.append({
        "id": current_id,
        "task_type": "llm",
        "required_capability": "llm",
        "input_data": {
            "prompt": f"""Complete the user's multi-step request by synthesizing all the information gathered.

User request: {user_message}

Provide a comprehensive response that:
1. Summarizes key findings from search/scrape results
2. Includes any code output or calculations
3. Lists all sources and URLs used
4. Mentions any downloadable files available

Be thorough but organized.""",
            "system_prompt": "You are a helpful assistant completing a multi-step task. Synthesize all gathered information into a clear, comprehensive response. Include sources and be specific.",
            "llm_role": "planner",
            "role": "planner",
        },
        "depends_on": all_previous if all_previous else [],
    })
    
    return WorkflowSpec(
        name=f"Multi-step: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "multi_step", "user_message": user_message, "tools_used": {
            "search": needs_search,
            "scrape": needs_scrape, 
            "code": needs_code,
            "download": needs_download
        }},
    )


def _build_file_analysis_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """File analysis workflow"""
    
    steps = []
    current_id = 1
    
    # Read all files
    files = intent.entities.get("files", [])
    if attachments:
        files.extend([a.get("path", "") for a in attachments])
    
    for file_path in files[:5]:  # Limit to 5 files
        steps.append({
            "id": current_id,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "file_reader",
                "args": {"file_path": file_path},
            },
            "depends_on": [],
        })
        current_id += 1
    
    # Analyze with LLM
    parent_ids = [s["id"] for s in steps] if steps else []
    
    # Build system prompt - include RAG context if available
    system_prompt = "You are a file analysis expert. Analyze the provided content and answer the user's question."
    
    if rag_context:
        system_prompt += "\n\nYou have access to the following relevant context from uploaded documents. Use this information to answer questions when relevant:\n\n" + rag_context
    
    steps.append({
        "id": current_id,
        "task_type": "llm",
        "required_capability": "llm",
        "input_data": {
            "prompt": f"Analyze the file contents. User request: {user_message}",
            "system_prompt": system_prompt,
            "rag_context": rag_context,
            "llm_role": "analyst",
            "role": "analyst",
        },
        "depends_on": parent_ids,
    })
    
    return WorkflowSpec(
        name=f"Analyze: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "file_analyze", "user_message": user_message, "has_rag_context": bool(rag_context)},
    )


def _build_file_create_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """File creation workflow - creates files with specified content"""
    import re
    
    # Try to extract filename from message
    file_patterns = [
        r'(?:save\s+(?:it\s+)?to|create|write|make|generate)\s+["\']?([a-zA-Z0-9_\-]+\.\w+)["\']?',
        r'["\']([a-zA-Z0-9_\-]+\.\w+)["\']',
        r'([a-zA-Z0-9_\-]+\.(?:py|txt|js|json|md|html|css))\b',
    ]
    
    filename = None
    for pattern in file_patterns:
        match = re.search(pattern, user_message, re.IGNORECASE)
        if match:
            filename = match.group(1)
            break
    
    if not filename:
        filename = "output.txt"
    
    # Check if this is a code file
    is_code_file = filename.endswith(('.py', '.js', '.ts', '.java', '.cpp', '.c', '.rb', '.go'))
    
    steps = []
    
    if is_code_file:
        # Generate code first
        steps.append({
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Generate the code for: {user_message}\n\nReturn ONLY the code content, no markdown code blocks or explanations.",
                "system_prompt": "You are a code generator. Output only valid, executable code. Do not include markdown formatting, code blocks, or explanations. Just the raw code.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [],
        })
        
        # Save to file
        steps.append({
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "file_writer",
                "args": {"path": filename, "mode": "write"},
                "extract_content_from_parent": True,
            },
            "depends_on": [1],
        })
        
        # Confirm
        steps.append({
            "id": 3,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Confirm that the file '{filename}' was created successfully. Summarize what the code does.",
                "system_prompt": "Confirm the file creation and briefly explain what the code does. Mention that the user can download the file.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [2],
        })
    else:
        # Generate content first
        steps.append({
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Generate the content for: {user_message}\n\nReturn ONLY the content to be saved, no explanations.",
                "system_prompt": "You are a content generator. Output only the content that should be saved to the file. No explanations or meta-commentary.",
                "llm_role": "writer",
                "role": "writer",
            },
            "depends_on": [],
        })
        
        # Save to file
        steps.append({
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "file_writer",
                "args": {"path": filename, "mode": "write"},
                "extract_content_from_parent": True,
            },
            "depends_on": [1],
        })
        
        # Confirm
        steps.append({
            "id": 3,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Confirm that the file '{filename}' was created successfully.",
                "system_prompt": "Confirm the file creation. Mention that the user can download the file.",
                "llm_role": "writer",
                "role": "writer",
            },
            "depends_on": [2],
        })
    
    return WorkflowSpec(
        name=f"Create File: {filename}",
        steps=steps,
        metadata={"intent": "file_create", "user_message": user_message, "filename": filename},
    )


def _build_shell_command_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Shell command execution workflow"""
    import re
    
    # Try to extract command from message
    command_patterns = [
        r'run\s+["\']?(.+?)["\']?\s*$',
        r'execute\s+["\']?(.+?)["\']?\s*$',
        r'command[:\s]+["\']?(.+?)["\']?\s*$',
    ]
    
    command = None
    for pattern in command_patterns:
        match = re.search(pattern, user_message, re.IGNORECASE)
        if match:
            command = match.group(1)
            break
    
    steps = [
        # Generate shell command based on user request
        {
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Generate a safe shell command for: {user_message}\n\nONLY output the shell command, nothing else. Use only safe commands like: ls, cat, head, tail, pwd, whoami, echo, stat, wc, du, df",
                "system_prompt": "You are a shell command generator. Output ONLY the command to run, nothing else. Use only safe, read-only commands. No semicolons or pipes with dangerous commands.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [],
        },
        # Execute the command
        {
            "id": 2,
            "task_type": "tool",
            "required_capability": "tool",
            "input_data": {
                "tool": "shell_command",
                "args": {"timeout": 10},
                "extract_command_from_parent": True,
            },
            "depends_on": [1],
        },
        # Explain results
        {
            "id": 3,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"Explain the shell command output for: {user_message}",
                "system_prompt": "Explain the command output in a clear, user-friendly way. If there were errors, explain what went wrong.",
                "llm_role": "coder",
                "role": "coder",
            },
            "depends_on": [2],
        },
    ]
    
    return WorkflowSpec(
        name=f"Shell: {user_message[:40]}...",
        steps=steps,
        metadata={"intent": "shell_command", "user_message": user_message},
    )


def _build_vision_analysis_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """Vision analysis workflow - analyze images with vision models"""
    
    print(f"🖼️ Building vision workflow...")
    print(f"   Attachments: {attachments}")
    print(f"   Intent entities: {intent.entities}")
    
    # Extract image references from attachments or entities
    image_paths = []
    
    if attachments:
        for att in attachments:
            if att.get("type") == "image":
                path = att.get("path") or att.get("id")
                if path:
                    image_paths.append(path)
                    print(f"   Found image from attachment: {path}")
    
    # Check entities for image IDs or paths
    if "images" in intent.entities:
        for img in intent.entities["images"]:
            if img and img not in image_paths:
                image_paths.append(img)
                print(f"   Found image from entities: {img}")
    
    print(f"   Total images: {len(image_paths)}")
    
    if not image_paths:
        # Fallback: simple chat if no images
        return _build_simple_chat(
            intent=intent,
            user_message=user_message + "\n\n(No images detected - please upload images for vision analysis)",
            attachments=attachments,
            conversation_history=conversation_history,
            rag_context=rag_context,
        )
    
    steps = [
        # Analyze images with vision model
        {
            "id": 1,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": user_message,
                "images": image_paths[:5],  # Limit to 5 images
                "temperature": 0.7,
            },
            "depends_on": [],
        },
    ]
    
    return WorkflowSpec(
        name=f"Vision: {user_message[:40]}...",
        steps=steps,
        metadata={
            "intent": "vision_analyze",
            "user_message": user_message,
            "image_count": len(image_paths[:5]),
        },
    )

def _build_discussion_workflow(
    intent: ClassifiedIntent,
    user_message: str,
    attachments: Optional[List[Dict]] = None,
    conversation_history: Optional[List[Dict]] = None,
    rag_context: Optional[str] = None,
) -> WorkflowSpec:
    """
    Build a workflow that triggers a multi-model discussion.
    
    Supports slash commands:
    - /discuss [query] - General multi-model consensus
    - /debate [query] - Models argue different perspectives
    - /consensus [query] - Models work toward agreement
    - /review [query] - Generate-critique-improve cycle
    """
    import re
    
    # Parse slash command if present
    mode = "consensus"  # Default mode
    query = user_message
    
    slash_patterns = {
        r'^/debate\s+': "debate",
        r'^/consensus\s+': "consensus", 
        r'^/review\s+': "review",
        r'^/discuss\s+': "consensus",  # Default to consensus for /discuss
        r'^/panel\s+': "expert_panel",
    }
    
    for pattern, mode_value in slash_patterns.items():
        match = re.match(pattern, user_message, re.IGNORECASE)
        if match:
            mode = mode_value
            query = user_message[match.end():].strip()
            break
    
    # If no slash command but has discussion keywords, extract query
    if query == user_message:
        # Remove common discussion trigger phrases
        query = re.sub(r'^(have\s+(the\s+)?models?\s+(discuss|debate)|let.?s\s+(discuss|debate)|models?,?\s+(discuss|debate))\s*:?\s*', '', query, flags=re.IGNORECASE)
    
    # Build workflow steps - discussion task followed by summary
    steps = [
        # Step 1: Discussion task (handled specially by orchestrator)
        {
            "id": 1,
            "task_type": "discussion",
            "required_capability": "discussion",
            "input_data": {
                "query": query,
                "mode": mode,
                "max_turns": 3,
                "conversation_history": conversation_history,
            },
            "depends_on": [],
        },
        # Step 2: LLM formats the discussion result
        {
            "id": 2,
            "task_type": "llm",
            "required_capability": "llm",
            "input_data": {
                "prompt": f"""Based on the multi-model discussion above, provide a clear, well-formatted response to the user's question: "{query}"

Include:
1. The main conclusion/answer
2. Key insights from different model perspectives
3. Any areas of agreement or disagreement

Be concise but thorough.""",
                "temperature": 0.6,
                "role": "synthesizer",
            },
            "depends_on": [1],
        },
    ]
    
    return WorkflowSpec(
        name=f"Discussion ({mode}): {query[:40]}...",
        steps=steps,
        metadata={
            "intent": "multi_model_discuss",
            "mode": mode,
            "query": query,
            "user_message": user_message,
        },
    )