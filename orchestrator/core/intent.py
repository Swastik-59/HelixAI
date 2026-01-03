"""
Intent Classification Module

Analyzes user messages to determine what kind of workflow to build.
This is the "brain" that decides how to handle each request.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import re


class IntentType(Enum):
    """Types of user intents we can handle"""
    SIMPLE_CHAT = "simple_chat"           # Just needs LLM response
    SUMMARIZE = "summarize"               # Summarize text/document
    RESEARCH = "research"                 # Web search + synthesis
    RAG_QUERY = "rag_query"               # Query knowledge base
    CODE_EXECUTE = "code_execute"         # Run Python code
    TOOL_USE = "tool_use"                 # Use specific tool (calculator, etc)
    MULTI_STEP = "multi_step"             # Complex multi-step reasoning
    FILE_ANALYZE = "file_analyze"         # Analyze uploaded file
    FILE_CREATE = "file_create"           # Create/write files
    SHELL_COMMAND = "shell_command"       # Execute shell commands
    VISION_ANALYZE = "vision_analyze"     # Analyze images with vision model
    VOICE_TRANSCRIBE = "voice_transcribe" # Transcribe audio to text
    VOICE_SPEAK = "voice_speak"           # Text-to-speech synthesis
    MULTI_MODEL_DISCUSS = "multi_model_discuss"  # Multi-model discussion


@dataclass
class ClassifiedIntent:
    """Result of intent classification"""
    intent_type: IntentType
    confidence: float
    entities: Dict[str, Any]  # Extracted entities (urls, file refs, etc)
    suggested_tools: List[str]
    requires_rag: bool
    requires_web_search: bool
    context_needed: bool


# Keyword patterns for intent detection
INTENT_PATTERNS = {
    IntentType.MULTI_MODEL_DISCUSS: [
        r'/discuss\b', r'/debate\b', r'/consensus\b', r'/review\b',
        r'\bmodels?\s+discuss\b', r'\bllms?\s+debate\b', r'\bmulti-?\s*model\b',
        r'\blet\b.*\bmodels?\b.*\bdiscuss\b', r'\bhave\b.*\bmodels?\b.*\bdebate\b',
        r'\bexpert\s+panel\b', r'\bround\s+robin\b',
    ],
    IntentType.MULTI_STEP: [
        r'\b1[.\)]', r'\b2[.\)]', r'\b3[.\)]',  # Numbered lists
        r'\bfirst\b.*\bthen\b', r'\bstep\s*\d', r'\band then\b',
        r'\bafter that\b', r'\bfinally\b', r'\bnext\b.*\bthen\b',
        r'\bmultiple\b', r'\bseveral\b.*\btasks\b',
    ],
    IntentType.SUMMARIZE: [
        r'\bsummarize\b', r'\bsummary\b', r'\btl;?dr\b', r'\bbrief\b',
        r'\bcondense\b', r'\bshorten\b', r'\bkey points\b', r'\bhighlights\b',
        r'\bscrape\b.*\burl\b', r'\bscrape\b.*\bhttp', r'\bscrape\b.*\bwebsite\b', 
        r'\bscrape\b.*\bsave\b', r'\bfetch\b.*\burl\b', r'\bget\b.*\bcontent\b.*\bfrom\b',
        r'\bdownload\b.*\bcontent\b', r'\bextract\b.*\bfrom\b.*\burl\b'
    ],
    IntentType.RESEARCH: [
        r'\bresearch\b', r'\bfind out\b', r'\blook up\b', r'\bsearch\b',
        r'\bwhat is\b', r'\bwho is\b', r'\bexplain\b', r'\btell me about\b',
        r'\bhow to\b', r'\bwhy\b.*\?', r'\bwhen\b.*\?', r'\bwhere\b.*\?',
        r'\bcurrent\b.*\b(price|status|weather|news)\b',
        r'\blatest\b', r'\brecent\b', r'\btoday\b', r'\b202[0-9]\b',
    ],
    IntentType.RAG_QUERY: [
        r'\bin my documents?\b', r'\bin the files?\b', r'\bfrom my\b',
        r'\bin my knowledge\b', r'\bmy data\b', r'\buploaded\b'
    ],
    IntentType.CODE_EXECUTE: [
        r'\brun\b.*\bcode\b', r'\bexecute\b', r'\bcalculate\b',
        r'\bcompute\b', r'\beval\b', r'\brun this\b',
        r'```python', r'```js', r'```javascript',  # Code blocks
        r'\bpython\b.*\bscript\b', r'\bscript\b.*\bpython\b',
        r'\bcreate\b.*\bpython\b', r'\bwrite\b.*\bpython\b',
        r'\bpython\b.*\bcode\b', r'\bcode\b.*\bpython\b',
        r'\bfibonacci\b', r'\bsort\b.*\balgorithm\b', r'\bfunction\b.*\bthat\b',
    ],
    IntentType.TOOL_USE: [
        r'\bcalculator\b', r'\bweather\b', r'\bconvert\b', r'\btranslate\b',
        r'\bmath\b', r'\b\d+\s*[\+\-\*\/]\s*\d+\b',  # Math expressions
        r'\bextract\b.*\burl\b',
        # Weather patterns
        r'\bweather\b.*\bin\b', r'\bweather\b.*\bat\b', r'\bweather\b.*\bfor\b',
        r'\bweather\b.*\bnow\b', r'\bcurrent\b.*\bweather\b', r'\bforecast\b',
        r'\btemperature\b.*\bin\b', r'\bhow.?s\s+the\s+weather\b',
        r'\bwhat.?s\s+the\s+weather\b', r'\bweather\s+in\s+\w+',
        # GitHub patterns
        r'\bgithub\b.*\brepo\b', r'\bgithub\b.*\brepository\b', r'\bgithub\b.*\buser\b',
        r'\bshow\b.*\bgithub\b', r'\bget\b.*\bgithub\b', r'\bfetch\b.*\bgithub\b',
        r'\bgithub\.com/[\w-]+/[\w-]+', r'\bgh\s+repo\b', r'\brepo\s+info\b',
        r'\bstars\b.*\bgithub\b', r'\bgithub\b.*\bstars\b',
        # Training data extraction patterns
        r'\btraining\s*data\b', r'\bfine\s*-?\s*tun', r'\bextract\b.*\bllm\b',
        r'\balpaca\b.*\bformat\b', r'\bsharegpt\b', r'\bjsonl\b.*\bformat\b',
        r'\bdataset\b.*\bfrom\b', r'\bcreate\b.*\bdataset\b',
    ],
    IntentType.FILE_ANALYZE: [
        r'\banalyze\b.*\bfile\b', r'\bread\b.*\bfile\b', r'\bparse\b',
        r'\bextract\b.*\bfrom\b', r'\bprocess\b.*\bdocument\b'
    ],
    IntentType.FILE_CREATE: [
        r'\bcreate\b.*\bfile\b', r'\bwrite\b.*\bfile\b', r'\bsave\b.*\bto\b',
        r'\bsave\b.*\bfile\b', r'\bmake\b.*\bfile\b', r'\bgenerate\b.*\bfile\b',
        r'\bcreate\b.*\.\w+\b', r'\bsave\b.*\.\w+\b',  # save to X.py, X.txt, etc.
        r'\bwrite\b.*\.\w+\b', r'\bput\b.*\bin\b.*\bfile\b',
    ],
    IntentType.SHELL_COMMAND: [
        r'\bshell\b', r'\bterminal\b', r'\bcommand\s*line\b', r'\bbash\b',
        r'\bls\b', r'\bpwd\b', r'\bcat\b', r'\bhead\b', r'\btail\b',
        r'\buse\b.*\bshell\b', r'\brun\b.*\bcommand\b', r'\bexecute\b.*\bcommand\b',
        r'\blist\b.*\bfiles\b', r'\bshow\b.*\bdirectory\b', r'\bcurrent\b.*\bdirectory\b',
    ],
    IntentType.VISION_ANALYZE: [
        r'\banalyze\b.*\bimage\b', r'\bimage\b.*\banalysis\b', r'\bwhat.?s\s+in\b.*\bimage\b',
        r'\bwhat.?s\s+in\b.*\bpicture\b', r'\bwhat.?s\s+in\b.*\bphoto\b',
        r'\bdescribe\b.*\bimage\b', r'\bdescribe\b.*\bpicture\b', r'\bdescribe\b.*\bphoto\b',
        r'\bdetect\b.*\bimage\b', r'\blocate\b.*\bin\b.*\bimage\b',
        r'\bwhat\s+(do|does)\s+you\s+see\b', r'\bidentify\b.*\bin\b.*\bimage\b',
        r'\bocr\b', r'\bread\b.*\btext\b.*\bfrom\b.*\bimage\b',
    ],
    IntentType.VOICE_TRANSCRIBE: [
        r'\btranscribe\b', r'\bconvert\b.*\baudio\b', r'\bspeech\s*to\s*text\b',
        r'\baudio\s*to\s*text\b', r'\bvoice\s*to\s*text\b', r'\bwhat\b.*\bsay\b.*\baudio\b',
        r'\brecording\b.*\btext\b', r'\blisten\b.*\bto\b', r'\bwhat\b.*\bsaid\b',
    ],
    IntentType.VOICE_SPEAK: [
        r'\bspeak\b', r'\bread\b.*\baloud\b', r'\btext\s*to\s*speech\b',
        r'\bsay\b.*\bout\s*loud\b', r'\bvoice\b.*\bthis\b', r'\btts\b',
        r'\bsynthesize\b.*\bspeech\b', r'\bconvert\b.*\bto\b.*\baudio\b',
        r'\bgenerate\b.*\baudio\b', r'\bread\b.*\bthis\b.*\bto\s*me\b',
    ],
}

# Tools that map to specific intents
TOOL_MAPPING = {
    IntentType.TOOL_USE: ["calculator", "unit_converter", "weather_tool"],
    IntentType.RESEARCH: ["web_search", "web_scraper"],
    IntentType.CODE_EXECUTE: ["code_executor", "file_writer"],
    IntentType.FILE_ANALYZE: ["file_reader"],
    IntentType.RAG_QUERY: ["rag_search"],
    IntentType.FILE_CREATE: ["file_writer", "file_editor"],
    IntentType.SHELL_COMMAND: ["shell_command"],
    IntentType.VISION_ANALYZE: ["vision_model"],
    IntentType.VOICE_TRANSCRIBE: ["voice_transcribe"],
    IntentType.VOICE_SPEAK: ["voice_synthesize"],
}


def classify_intent(
    message: str,
    has_attachments: bool = False,
    conversation_history: Optional[List[Dict]] = None,
    attachments: Optional[List[Dict]] = None
) -> ClassifiedIntent:
    """
    Classify the user's intent from their message.
    
    Args:
        message: The user's input message
        has_attachments: Whether files were uploaded
        conversation_history: Previous messages for context
        attachments: List of attachment metadata (type, path, etc.)
    
    Returns:
        ClassifiedIntent with type, confidence, and metadata
    """
    message_lower = message.lower()
    
    # Check if this has image attachments - prioritize vision analysis
    has_images = False
    image_paths = []
    if attachments:
        for att in attachments:
            # Check both type field and file extension
            is_image = (
                att.get("type") == "image" or
                any(
                    att.get("filename", "").lower().endswith(ext)
                    for ext in [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"]
                )
            )
            if is_image:
                has_images = True
                image_path = att.get("path") or att.get("id")
                if image_path:
                    image_paths.append(image_path)
                print(f"🖼️ Image attachment detected: {att.get('filename', 'unknown')}")
    
    # If has images and message is about vision/analysis, route to VISION_ANALYZE
    if has_images:
        print(f"🖼️ Image attachments found ({len(image_paths)}), checking if vision intent...")
        vision_keywords = ["analyze", "describe", "what", "image", "picture", "photo", "see", "detect", "identify", "tell", "about", "this", "img"]
        message_has_vision_keyword = any(kw in message_lower for kw in vision_keywords)
        
        # If message is short or contains vision keywords, use VISION_ANALYZE
        if message_has_vision_keyword or len(message.strip()) < 50:
            print(f"✅ Routing to VISION_ANALYZE intent (confidence: 0.95)")
            return ClassifiedIntent(
                intent_type=IntentType.VISION_ANALYZE,
                confidence=0.95,
                entities={"images": image_paths},
                suggested_tools=["vision_model"],
                requires_rag=False,
                requires_web_search=False,
                context_needed=False
            )
    
    # Check if this is a follow-up/conversational question (references "my", "I", "you said", etc.)
    # These should use SIMPLE_CHAT with context, not trigger research
    conversational_patterns = [
        r'\bmy name\b', r'\bmy favorite\b', r'\bi told you\b', r'\bi said\b',
        r'\byou said\b', r'\bwhat did i\b', r'\bwhat did you\b', r'\babout me\b',
        r'\bremember\b.*\bi\b', r'\bearlier\b', r'\bjust now\b', r'\bprevious\b',
        r'\bwhat i\b', r'\bwho am i\b', r'\bdo you know\b.*\bme\b',
    ]
    
    is_conversational = conversation_history and any(
        re.search(p, message_lower) for p in conversational_patterns
    )
    
    # Check if asking about real-world facts that need web search
    # Even in follow-ups, questions about death, news, events, etc. should search web
    factual_patterns = [
        r'\bdeath\b', r'\bdied\b', r'\bborn\b', r'\bage\b', r'\bbirthday\b',
        r'\bnet worth\b', r'\bsalary\b', r'\bmarried\b', r'\bwife\b', r'\bhusband\b',
        r'\bnews\b', r'\brecent\b', r'\blatest\b', r'\btoday\b', r'\byesterday\b',
        r'\bcurrent\b', r'\b202[0-9]\b',  # Years 2020-2029
        r'\belection\b', r'\bpresident\b', r'\bpolitician\b', r'\bcelebrity\b',
        r'\bcontrovers\b', r'\bscandal\b', r'\barrest\b', r'\baccident\b',
        r'\bhis\b.*\b(death|life|career|age|wife|family)\b',
        r'\bher\b.*\b(death|life|career|age|husband|family)\b',
        r'\btheir\b.*\b(death|company|news)\b',
    ]
    
    needs_factual_search = any(re.search(p, message_lower) for p in factual_patterns)
    
    # Check if previous message mentioned a person (for pronoun resolution)
    mentioned_person = False
    if conversation_history:
        recent_messages = conversation_history[-4:]  # Check last 4 messages
        person_indicators = [
            r'\bwho is\b', r'\bdo you know\b', r'\btell me about\b',
            r'\b[A-Z][a-z]+ [A-Z][a-z]+\b',  # Proper names pattern
        ]
        for msg in recent_messages:
            content = msg.get('content', '').lower()
            if any(re.search(p, content, re.IGNORECASE) for p in person_indicators):
                mentioned_person = True
                break
    
    # If asking factual questions about a previously mentioned person, use RESEARCH
    if needs_factual_search and mentioned_person:
        return ClassifiedIntent(
            intent_type=IntentType.RESEARCH,
            confidence=0.9,
            entities=extract_entities(message),
            suggested_tools=["web_search"],
            requires_rag=False,
            requires_web_search=True,
            context_needed=True
        )
    
    # If it's a conversational follow-up (not factual), use simple chat
    if is_conversational and not needs_factual_search:
        return ClassifiedIntent(
            intent_type=IntentType.SIMPLE_CHAT,
            confidence=0.95,
            entities={},
            suggested_tools=[],
            requires_rag=False,
            requires_web_search=False,
            context_needed=True
        )
    
    # Score each intent type
    scores: Dict[IntentType, float] = {}
    
    for intent_type, patterns in INTENT_PATTERNS.items():
        score = 0.0
        for pattern in patterns:
            if re.search(pattern, message_lower):
                score += 1.0
        scores[intent_type] = score
    
    # Boost TOOL_USE for weather queries (we have a weather plugin!)
    if any(kw in message_lower for kw in ['weather', 'temperature', 'forecast', 'climate']):
        scores[IntentType.TOOL_USE] = scores.get(IntentType.TOOL_USE, 0) + 3.0  # Strong boost
    
    # Boost TOOL_USE for GitHub queries (we have a GitHub plugin!)
    if any(kw in message_lower for kw in ['github', 'gh repo', 'repository', 'github.com']):
        scores[IntentType.TOOL_USE] = scores.get(IntentType.TOOL_USE, 0) + 3.0  # Strong boost
    
    # File attachment handling
    if has_attachments:
        scores[IntentType.FILE_ANALYZE] = scores.get(IntentType.FILE_ANALYZE, 0) + 2.0
        scores[IntentType.SUMMARIZE] = scores.get(IntentType.SUMMARIZE, 0) + 1.0
    
    # Extract entities first to check for URLs
    entities = extract_entities(message)
    
    # URL handling - if URLs present, boost SUMMARIZE intent
    if entities.get("urls"):
        scores[IntentType.SUMMARIZE] = scores.get(IntentType.SUMMARIZE, 0) + 2.0
    
    # Find best match
    if scores:
        best_intent = max(scores, key=lambda k: scores[k])
        best_score = scores[best_intent]
    else:
        best_intent = IntentType.SIMPLE_CHAT
        best_score = 0.0
    
    # Default to simple chat if no strong signal
    if best_score < 1.0:
        best_intent = IntentType.SIMPLE_CHAT
        confidence = 0.9  # High confidence for default
    else:
        confidence = min(1.0, best_score / 3.0)  # Normalize to 0-1
    
    # Determine tools needed
    suggested_tools = TOOL_MAPPING.get(best_intent, [])
    
    # Determine if RAG/web search needed
    requires_rag = best_intent == IntentType.RAG_QUERY or has_attachments
    requires_web_search = best_intent == IntentType.RESEARCH
    context_needed = best_intent in [IntentType.MULTI_STEP, IntentType.SUMMARIZE]
    
    return ClassifiedIntent(
        intent_type=best_intent,
        confidence=confidence,
        entities=entities,
        suggested_tools=suggested_tools,
        requires_rag=requires_rag,
        requires_web_search=requires_web_search,
        context_needed=context_needed,
    )


def extract_entities(message: str) -> Dict[str, Any]:
    """Extract useful entities from the message"""
    entities: Dict[str, Any] = {}
    
    # Extract URLs
    url_pattern = r'https?://[^\s<>"{}|\\^`\[\]]+'
    urls = re.findall(url_pattern, message)
    if urls:
        entities["urls"] = urls
    
    # Extract file paths
    file_pattern = r'["\']?([/\\]?[\w\-./\\]+\.(txt|pdf|md|py|js|json|csv|xlsx?))["\']?'
    files = re.findall(file_pattern, message, re.IGNORECASE)
    if files:
        entities["files"] = [f[0] for f in files]
    
    # Extract math expressions
    math_pattern = r'(\d+(?:\.\d+)?(?:\s*[\+\-\*\/\^\%]\s*\d+(?:\.\d+)?)+)'
    math_exprs = re.findall(math_pattern, message)
    if math_exprs:
        entities["math_expressions"] = math_exprs
    
    # Extract quoted strings (likely important content)
    quote_pattern = r'["\']([^"\']+)["\']'
    quotes = re.findall(quote_pattern, message)
    if quotes:
        entities["quoted_content"] = quotes
    
    return entities
