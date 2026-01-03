# 🗺️ HelixAI Development Roadmap

## 🌟 Vision

HelixAI is a fully local, privacy-first multi-agent AI system that brings ChatGPT-level intelligence to your desktop.
It features distributed workers, real-time orchestration, RAG capabilities, web tools, a modern desktop UI, and complete observability — all running on your machine.

**Its mission:**
> Deliver a powerful, extensible LLM agent system that feels as smooth as ChatGPT but runs fully offline and customizable.

---

## 💎 Key Differentiators

- **100% local execution** (Ollama, Qdrant, local tools)
- **Multi-agent worker architecture** using Redis Streams
- **Automatic workflow generation** (intent → DAG → tools → LLM)
- **ChatGPT-style Electron desktop app**
- **Real-time streaming responses**
- **Rich tool ecosystem** (search, scraping, code execution)
- **End-to-end observability** (Prometheus + Grafana)
- **Persistent chat sessions** with PostgreSQL
- **Conversation memory** across messages
- **Uncensored local AI** (artifish/llama3.2-uncensored)

---

## 🎉 Current Status: Phase 5 COMPLETE (Production Ready!)

HelixAI is now a fully-featured, production-grade AI agent system:
- ✅ **Self-correction & replanning** (Phase 4)
- ✅ **Long-term memory** with semantic search (Phase 5.4)
- ✅ **Parallel task execution** for faster workflows (Phase 5.5)
- ✅ **Auto-summarization** of long conversations (Phase 5.4+)
- ✅ **Enhanced file tools** (shell_command, file_writer, file_editor)
- ✅ **Enhanced error messages** with actionable suggestions
- ✅ **Multi-model LLM routing** (specialist agents)

→ **HelixAI is now a complete AI agent system ready for real-world use!**

---

## ✅ Phase 1: Real AI Integration — COMPLETE

### Priority 1.1: LLM Integration
**Implemented:**
- Ollama integration (real LLMs)
- GPU-optimized models for RTX 4060 (8GB)
- **Upgraded primary model → artifish/llama3.2-uncensored**
- Token usage tracking
- Parent context propagation

### Priority 1.2: Tool Worker Enhancement
**Implemented Tools:**
\`\`\`python
tools = {
    "web_search": DuckDuckGo search (ddgs package, worldwide region),
    "code_executor": sandboxed Python execution,
    "file_reader": workspace file access,
    "web_scraper": BeautifulSoup scraping with JS detection,
}
\`\`\`

**Features:**
- Tool registry & schema validation
- Beautiful formatted scraping output
- Scraped content download
- Safe isolated code execution
- JavaScript-rendered page detection (React, Next.js, Angular, Vue)

### Priority 1.3: RAG Worker
**Implemented:**
- Qdrant vector DB
- Document ingestion pipeline
- Sentence-transformers embeddings
- Semantic similarity search
- Automatic RAG context injection

---

## ✅ Phase 2: Observability — COMPLETE

### Priority 2.1: Prometheus Metrics
- \`helixai_tasks_total\`
- \`helixai_task_duration_seconds\`
- \`helixai_active_tasks\`
- \`helixai_queue_depth\`
- \`helixai_active_workers\`
- \`helixai_api_latency_seconds\`

### Priority 2.2: Grafana Dashboards
- Active workers & tasks
- Tasks per minute
- Success rate
- Task duration
- Queue depth

### Priority 2.3: Structured Logging
- JSON logs via \`structlog\`
- Trace ID + Request ID
- Workflow & task logging

---

## ✅ Phase 3: Desktop Application — COMPLETE

### Priority 3.1: Electron + React Setup
**Stack:** Electron 28, React 18, TypeScript, Vite, Tailwind, React Query

### Priority 3.2: ChatGPT-Style Interface
- Chat-only interaction
- SSE streaming
- Intent classification
- Hidden DAG orchestration
- Modern violet/indigo theme

### Priority 3.3: Chat Persistence
- PostgreSQL storage
- Autosave
- Chat history sidebar
- Delete & load sessions

### Priority 3.4: RAG Integration
- File upload
- Document management
- Automatic context injection

### Priority 3.5: Tools in UI
- Web search results
- Scraped page previews
- Code execution output
- Download outputs

### Priority 3.6: System Features
- Metrics dashboard
- Worker cleanup
- Dark/light theme
- WSL compatibility
- React Query optimization

---

## ✅ Phase 4: Agent Intelligence — COMPLETE

### ✅ Priority 4.1: Multi-Step Reasoning (COMPLETE)
- Multi-step detection
- Tool-chain generation
- Web search → scrape → summarize pipeline
- Code generator → executor pipeline
- Output propagation

### ✅ Priority 4.2: Conversation Memory (COMPLETE)
- Full history passed to LLM
- Ollama Chat API integration
- Follow-up detection
- Natural multi-turn responses

### ✅ Priority 4.3: Token Streaming (COMPLETE)
- True token-by-token streaming
- Redis pub/sub distribution
- SSE to frontend

### ✅ Priority 4.4: Enhanced Intent Classification & Self-Correction (COMPLETE)
**Done:**
- Pattern detection
- Follow-up recognition
- Improved heuristics for research/factual questions
- Tool heuristics (scraping, code execution patterns)
- Pronoun resolution for follow-up queries
- **Intelligent failure analysis** (NEW!)
- **Automatic replanning with alternative strategies** (NEW!)
- **Confidence scoring for all worker outputs** (NEW!)
- **Dynamic task insertion during workflow execution** (NEW!)
- **Quality-based output evaluation** (NEW!)

**Implementation Details:**
- Created `orchestrator/core/self_correction.py` with:
  - `analyze_failure()` - Classifies failure types (network, empty results, syntax errors, etc.)
  - `create_recovery_plan()` - Generates alternative task sequences
  - `evaluate_output_quality()` - Scores task outputs and triggers quality improvements
- Updated workers to report confidence scores (0.0-1.0)
- Enhanced `complete_task` endpoint with intelligent recovery logic
- Supports multiple recovery strategies:
  - Empty search → web scraper or LLM fallback
  - Invalid URL → search for correct URL
  - Code syntax error → LLM fixes code → retry execution
  - Low quality output → trigger improvement plan
- Test suite in `scripts/test_self_correction.py`

---

## ✅ Phase 4.5: Polish & Stability — COMPLETE

### Priority 4.5.1: Web Tools Enhancement
- [x] ddgs upgrade
- [x] Worldwide region
- [x] JS detection
- [x] Improved fallback messages
- [ ] ~~Headless browser~~ *(excluded)*

### Priority 4.5.2: UI/UX Improvements
- [x] Sidebar fixes
- [x] Reduced lag
- [x] Reasoning steps display (collapsible, shows what the AI is doing)
- [x] Loading states (sidebar skeleton, streaming indicators)
- [x] Desktop-native feel (minimal design, system fonts)
- [x] Simple greeting + time on welcome screen
- [x] Session persistence (separate from workflow IDs)

### Priority 4.5.3: Robustness
- [x] Retry logic (exponential backoff in BaseWorker)
- [x] Ollama recovery (health checks + wait-for-recovery)
- [x] Worker health diagnostics (/health, /ready, /metrics endpoints)
- [x] User-friendly error messages (connection, model, search errors)

### Priority 4.5.4: Grounding & Accuracy
- [x] Smart web search for factual questions (death, news, dates, etc.)
- [x] Pronoun resolution in search queries ("his death" → "Charlie Kirk's death")
- [x] Parent output propagation (search results properly passed to LLM)
- [x] Strong prompting to use search results over training data
- [x] Improved step labels and summaries in reasoning display

---

## 💡 Phase 5: Advanced Features — ✅ COMPLETE

### 🔹 5.1 Specialist LLM Workers — ✅ COMPLETE
**Implemented:**
- ✅ Multi-model support in LLM worker (get_client_for_role)
- ✅ Specialist agent definitions (researcher, coder, analyst, writer)
- ✅ Role-based model selection (different models for different tasks)
- ✅ Specialist routing in workflow builder (_llm_role_for_intent)

### 🔹 5.2 Plugin & Tools Ecosystem — ✅ COMPLETE

**Implemented Tools:**
- ✅ `web_search` - DuckDuckGo search (ddgs package)
- ✅ `web_scraper` - BeautifulSoup with JS detection
- ✅ `code_executor` - Sandboxed Python execution
- ✅ `file_reader` - Read files from workspace
- ✅ `extract_training_data` - Convert conversations to training formats
- ✅ `shell_command` - Safe shell execution with security checks
- ✅ `file_writer` - Write files to workspace
- ✅ `file_editor` - Edit existing files (replace, insert, delete)

**Tool Features:**
- Security sandboxing (blocked commands, safe directories)
- Output size limits (prevent memory overflow)
- Timeout protection (max 120s for shell commands)
- Error handling with enhanced messages

### 🔹 5.3 Dynamic "Agent Brain" — ✅ COMPLETE
**Implemented:**
- ✅ Automatic task decomposition (create_plan)
- ✅ Multi-step workflow planning
- ✅ Specialist agent selection based on task type
- ✅ Self-correction engine (classify_failure, create_recovery_plan)
- ✅ Confidence scoring (workers report quality metrics)
- ✅ Quality evaluation (evaluate_output_quality)
- ✅ Recovery strategy generation (6 predefined + LLM fallback)

> **HelixAI now has true agentic capabilities with self-reflection!**

### 🔹 5.4 Long-Term Memory — ✅ COMPLETE

**Implemented Features:**
- ✅ **Memory storage** in Qdrant vector database
- ✅ **5 memory types**: FACT, PREFERENCE, SUMMARY, CONTEXT, LEARNED
- ✅ **Automatic extraction** from conversations using pattern matching
- ✅ **Semantic search** for relevant memories
- ✅ **Contextual injection** into LLM prompts
- ✅ **Memory importance** scoring (0.0-1.0)
- ✅ **Access tracking** (usage count, last accessed)
- ✅ **Memory browser UI** in desktop app
- ✅ **Full CRUD API** for memory management
- ✅ **Memory stats** and filtering by type
- ✅ **Auto-summarization** of conversations (every 20 messages)

### 🔹 5.5 Performance Optimizations — ✅ COMPLETE
**Implemented:**
- ✅ **Parallel task execution** in scheduler (asyncio.gather)
- ✅ Independent tasks enqueue concurrently
- ✅ Reduced workflow completion time
- ✅ Better resource utilization

### 🔹 5.6 Enhanced Error Handling — ✅ COMPLETE
**Implemented:**
- ✅ Enhanced error catalog with user-friendly messages
- ✅ Actionable suggestions for common errors
- ✅ Auto-detection of error types
- ✅ Formatted errors for API and chat UI
- ✅ Technical details preserved for debugging
- UI: `desktop/src/components/pages/MemoryBrowser.tsx`
- Tests: `scripts/test_memory.py`

### 🔹 5.5 Advanced Workflow Engine
- Parallel tasks
- Fallback model selection
- Retry logic
- Workflow caching
- Checkpoints & recovery
- Step-level monitoring

### 🔹 5.6 Vision & Voice (Multimodal) — ✅ COMPLETE

**Vision:** ✅
- ✅ Image analysis (LLaVA integration via Ollama)
- ✅ Multi-image support (up to 5 images)
- ✅ Image upload API and storage
- ✅ Vision intent classification
- ✅ Desktop UI image picker

**Voice:** ✅
- ✅ Whisper STT (Speech-to-Text via openai-whisper)
- ✅ Piper/espeak-ng TTS (Text-to-Speech)
- ✅ Voice input button in chat UI
- ✅ Audio player component
- ✅ Voice mode panel (push-to-talk)
- ✅ Auto-speak responses option
- ✅ Audio recording storage and management
- ✅ Voice API routes (/api/v1/voice/*)

---

### 🔹 5.7 Multi-Model Discussions (Live Panel) — ✅ COMPLETE

**Implemented:**
- ✅ Multi-model discussion orchestration service (turn-based)
- ✅ Discussion modes: debate, consensus, review, round_robin, expert_panel
- ✅ Real-time streaming to UI (Redis pub/sub → WebSocket/SSE)
- ✅ Desktop slide-over panel showing model “communication” live
- ✅ Slash commands to trigger discussions from the chat input
- ✅ Immediate stop support (UI Stop button + API stop endpoint)

**Key APIs (new):**
- `GET /api/v1/discussions/models`
- `POST /api/v1/discussions`
- `GET /api/v1/discussions/{id}`
- `GET /api/v1/discussions/{id}/stream` (SSE)
- `WS /api/v1/discussions/{id}/ws`
- `POST /api/v1/discussions/{id}/stop`

---

## 🚧 Phase 6: Model Quality & Prompting (Next)

Phase 6 is about improving consistency, controllability, and quality of outputs across workflows.

### 🔹 6.1 Prompt Optimization Fine-Tuned Model

> ⚠️ **FUTURE WORK** — Not to be implemented until Phase 6.1 begins.

#### What It Is
A **Prompt Optimizer** is a specialized fine-tuned LLM that transforms raw user prompts into highly effective, detailed, and structured prompts for downstream models.

It acts as:
- Prompt Engineer / Instruction Rewriter
- Meta-Model / Task Clarifier
- Query Enhancer / Planner Assistant

**Instead of answering users directly, it rewrites intent into optimized prompts** that help coding, creative, research, RAG, and agent models perform significantly better.

#### Why This Matters
User prompts are often vague, incomplete, lacking structure, missing role guidance, or not specific to the task.

**The Optimizer produces:**
- Clearer, structured prompts
- Multi-step instructions
- Better role definitions
- Improved detail & tone
- Tool usage hints
- More deterministic quality

**Results in:**
- Better reasoning & coding
- More accurate research
- Consistent workflows
- Better creative writing
- Fewer hallucinations
- Superior agent performance

This is how **Devin, AutoGPT Turbo, CrewAI, ReAct/LangGraph, OpenAI Assistants** achieve high-quality results. The Prompt Optimizer gives HelixAI similar power — *100% locally*.

#### Why Uncensored Base Model
Using `artifish/llama3.2-uncensored` because:
- Never refuses prompts
- Never filters content
- Preserves raw user intent
- Allows all personal/private prompts
- Ensures rewritten prompts aren't blocked

A censored model would modify intent, refuse prompts, remove content, and interfere with agents. An uncensored optimizer ensures predictable behavior.

#### What the Optimizer Should Learn
- Expand vague prompts → rich expert instructions
- Add step-by-step breakdowns
- Specify roles ("You are a senior engineer...")
- Add formatting rules & constraints
- Improve clarity and detail
- Optimize for HelixAI's tools & workers
- Preserve ALL user content without omission

**Example:**
```
Input: "help me make a react site"

Output: "You are a senior React/Tailwind engineer. Provide a 
complete step-by-step plan to build a responsive modern website. 
Include project setup, folder structure, main components, routing, 
hooks, state management, API calls, and deployment steps. Provide 
clean example code using functional components and TailwindCSS."
```

#### Implementation Requirements (When Phase 6.1 Begins)
1. Dataset builder (`input → optimized_output`)
2. Synthetic dataset generation helpers
3. QLoRA training script (8GB VRAM optimized)
4. Tokenizer + model loading config
5. Formatting templates
6. Inference pipeline
7. LoRA → GGUF converter
8. Ollama Modelfile for deployment
9. Documentation & examples

---

## 🧩 What’s Next (High Impact)

1. ~~**Discussion persistence** (store transcripts + final answer in DB, list/reopen past discussions)~~ ✅ DONE
2. ~~**Cancellation correctness** (propagate stop into in-flight model calls more aggressively; ensure workers clean up quickly)~~ ✅ DONE
3. ~~**UI polish for discussions** (clear "stopped" state, disable inputs appropriately, consistent completion messaging)~~ ✅ DONE
4. ~~**Workflow ↔ discussion integration** (optional: let workflows spawn a discussion step for hard questions)~~ ✅ DONE
5. **Prompt optimizer (Phase 6.1)** (start dataset + LoRA pipeline when ready)

---

## 📊 Progress Summary

| Phase | Status | Completion |
|-------|--------|------------|
| Phase 1: AI Integration | ✅ Done | 100% |
| Phase 2: Observability | ✅ Done | 100% |
| Phase 3: Desktop App | ✅ Done | 100% |
| Phase 4: Agent Intelligence | ✅ Done | 100% |
| Phase 4.5: Polish & Stability | ✅ Done | 100% |
| Phase 5: Advanced Features | ✅ Done | 100% |
| Phase 6: Model Quality & Prompting | 💡 Future | 0% |

---

---

## 🎯 Quick Start

```bash
# Start all services
./start.sh

# Or manually:
docker-compose up -d  # PostgreSQL, Redis, Qdrant
source venv/bin/activate

# Terminal 1: Orchestrator
uvicorn orchestrator.main:app --reload

# Terminal 2-4: Workers
python -m workers.dummy_worker.dummy_worker
python -m workers.llm_worker.llm_worker
python -m workers.tools_worker.tool_worker
python -m workers.rag_worker.rag_worker

# Terminal 5: Desktop UI
cd desktop && npm run dev
```

---

## 📝 Comprehensive Test Prompt

**To test ALL features of HelixAI in one conversation, use this prompt sequence:**

```
1. Memory Extraction Test:
"My name is Alex and I work as a software engineer at TechCorp in San Francisco. I really like Python and distributed systems, but I don't like PHP. I prefer dark mode UIs."

2. Web Search + RAG Test:
"What's the latest news about AI developments in 2024? Also search for information about quantum computing breakthroughs."

3. Code Execution Test:
"Write and execute Python code to calculate the Fibonacci sequence up to 20 numbers, then visualize it with matplotlib."

4. File Operations Test:
"Create a file called test.txt with some sample data, then read it back and show me the contents. After that, edit line 2 to say 'Modified line'."

5. Shell Command Test:
"Use shell commands to list files in the current directory and show me system information like CPU and memory."

6. Web Scraping Test:
"Scrape the content from https://news.ycombinator.com and summarize the top 5 stories."

7. Multi-Step Planning Test:
"I need to research electric vehicles, find the top 3 models, compare their specs, and create a summary document with pros/cons for each."

8. RAG Knowledge Base Test:
(Upload a document first via /rag/upload)
"Search my uploaded documents for information about [topic in your document]."

9. Long-Term Memory Retrieval:
"Based on what you know about me from our previous conversation, recommend 3 Python projects I might enjoy."

10. Self-Correction Test:
(Intentionally ask for something that might fail)
"Search for a URL that doesn't exist: https://thisdoesnotexist123456.com/page"

11. Conversation Summarization:
(After 20+ messages, the system will auto-summarize)
"Can you remind me what we've discussed so far?"

12. Specialist Agent Test:
"Write a production-ready FastAPI endpoint with error handling, type hints, and documentation."

13. Parallel Execution Test:
"At the same time: 1) search for Python tutorials, 2) check the weather in Tokyo, 3) calculate prime numbers up to 100"

14. Error Recovery Test:
"Try to connect to a database that doesn't exist, then suggest alternatives."
```

**Expected Behaviors:**
- ✅ Memory extraction from message 1 (name, job, preferences)
- ✅ Web searches return DuckDuckGo results with citations
- ✅ Code executes safely and returns output
- ✅ File operations create/read/edit files in workspace
- ✅ Shell commands run with security restrictions
- ✅ Web scraping extracts and formats content
- ✅ Multi-step plans show reasoning steps in UI
- ✅ RAG returns relevant chunks from uploaded docs
- ✅ Memory retrieval injects personal context into responses
- ✅ Failed tasks trigger recovery tasks automatically
- ✅ Auto-summarization every 20 messages
- ✅ Specialist routing uses appropriate models
- ✅ Independent tasks execute concurrently
- ✅ Enhanced error messages with actionable suggestions

---

## **Architecture**

```
                     Desktop (Electron)
                ┌──────────────────────┐
                │  React + Electron UI  │
                │  - Chat UI (SSE)      │
                │  - Workflow actions    │
                └──────────┬───────────┘
                         │
                         ▼
               ┌─────────────────────────────────┐
               │        Orchestrator (API)       │
               │  - FastAPI REST & SSE endpoints  │
               │  - Intent classifier & builder  │
               │  - Scheduler (DAG → enqueue)    │
               │  - Publishes tasks to Redis     │
               │    streams: helixai:llm,        │
               │    helixai:tool, helixai:rag    │
               └──────────┬──────────┬──────────┘
                      │          │
          ┌─────────────────┘          └─────────────────┐
          │                                        │
          ▼                                        ▼
     ┌────────────────────┐                    ┌────────────────────┐
     │    Worker Layer     │                    │   Infrastructure   │
     │ (consumers of Redis)│                    │    & Services      │
     └────────────────────┘                    └────────────────────┘
          │                                        │
  ┌───────────┼───────────┐          ┌─────────────────┼─────────────────┐
  ▼           ▼           ▼          ▼                 ▼                 ▼
┌────┐     ┌──────┐    ┌─────┐   ┌────────┐       ┌──────────┐     ┌──────────┐
│LLM │     │Tool  │    │RAG  │   │Redis   │       │Postgres  │     │Qdrant    │
│Worker│    │Worker│    │Worker│   │Streams  │       │(Workflows)│     │(Vectors) │
│(Ollama)│  │(ddgs, │    └─────┘   └────────┘       └──────────┘     └──────────┘
└────┘     │ scraper)│

Notes:
- Orchestrator publishes tasks to capability-specific Redis streams; workers consume and ack.
- LLM worker talks to local Ollama (chat + streaming); Tool worker runs search/scraper/code tools.
- RAG worker uses Qdrant for vector storage and similarity; Orchestrator injects RAG context into LLM tasks.
- Prometheus / Grafana scrape Orchestrator & workers for metrics and dashboards.
- PostgreSQL stores Workflows, Tasks, and chat persistence.

```
