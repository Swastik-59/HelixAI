# HelixAI - AI Agent Coding Instructions

## 🏗️ Architecture Overview

**HelixAI** is a distributed multi-agent AI orchestration platform using capability-based task routing. Think Netflix's workflow engine meets LangChain's agent orchestration.

### Core Components

1. **Orchestrator** (`orchestrator/`) - FastAPI service managing workflows/tasks
2. **Workers** (`workers/`) - Specialized agents consuming from Redis Streams
3. **Redis Streams** - Capability-specific message queues (`helixai:llm`, `helixai:tool`, `helixai:dummy`)
4. **PostgreSQL** - Persistent storage for workflows, tasks, dependencies
5. **Scheduler** (`orchestrator/core/scheduler/`) - DAG dependency resolver, enqueues PENDING→QUEUED

### Data Flow

```
API Request → Workflow Created (DB) → Tasks Created (PENDING)
  ↓
Scheduler checks dependencies → Tasks enqueued to capability stream (QUEUED)
  ↓
Worker pulls from stream → Executes task (RUNNING) → Reports completion (COMPLETED)
  ↓
Parent output propagated to child tasks → Workflow auto-completes
```

**Critical Pattern**: `required_capability` field determines which Redis stream receives the task:
- `capability="llm"` → `helixai:llm` stream → LLM worker consumes
- `capability="tool"` → `helixai:tool` stream → Tool worker consumes
- No capability → `helixai:tasks` stream (default)

See `RedisQueue.get_stream_name_for_capability()` in `orchestrator/messaging/redis_queue.py`.

## 🔧 Development Workflow

### Start System (Manual Testing)
```bash
# Terminal 1: Orchestrator
source venv/bin/activate
uvicorn orchestrator.main:app --reload

# Terminal 2-4: Workers
source venv/bin/activate
python -m workers.dummy_worker.dummy_worker
python -m workers.llm_worker.llm_worker  # or llm_worker_simple for testing
python -m workers.tools_worker.tool_worker
```

### Run Tests
```bash
# Full automated test (starts everything, runs tests, cleans up)
source venv/bin/activate
python scripts/test_all_auto.py

### Environment Setup
```bash
# .env file required (see docker-compose.yml for credentials)
DATABASE_URL=postgresql+asyncpg://helixai:helixai_pass@localhost:5432/helixai_db
REDIS_URL=redis://localhost:6379

# Optional: LLM configuration
LLM_PROVIDER=ollama  # ollama
LLM_MODEL=llama3
```

## 📦 Python Module Structure

**Critical**: Workers use `python -m` invocation, requiring proper package structure:

```python
# ✅ CORRECT: Full module path
python -m workers.llm_worker.llm_worker

# ❌ WRONG: Incomplete path
python -m workers.llm_worker  # Missing file name
```

All worker directories have `__init__.py` files that should contain **only comments** to avoid circular imports. Workers are run as modules, not imported.

## 🔨 Adding New Workers

### Worker Implementation Pattern
```python
# workers/new_worker/new_worker.py
from workers.base.worker import BaseWorker

class NewWorker(BaseWorker):
    def __init__(self):
        # Capability determines which stream to listen to
        super().__init__(worker_type="new", capabilities=["new_capability"])
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        # 1. Extract input_data
        input_data = task_data.get("input_data", {})
        
        # 2. Process task (your logic here)
        result = await process_task(input_data)
        
        # 3. Return standard format
        return {
            "status": "success",
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "output_data": result  # This propagates to child tasks
        }

if __name__ == "__main__":
    asyncio.run(NewWorker().start())
```

### Update Test Script
Add worker to `scripts/test_all_auto.py`:
```python
new_worker = start_process(["python", "-m", "workers.new_worker.new_worker"])
```

### Stream Creation
Streams auto-create on first push. Consumer groups auto-create in `RedisQueue.connect()`.

## 🚨 Common Pitfalls

### Worker Not Consuming Tasks
**Symptom**: `redis-cli XLEN helixai:llm` shows messages, but worker idle  
**Causes**:
1. Worker not started with correct module path
2. Stream name mismatch (check `get_stream_name_for_capability()`)
3. Missing SQLAlchemy/dependencies (`pip install -r requirements.txt`)

**Debug**: Check worker logs for `✅ Worker will listen to stream: helixai:XXX`

### Tasks Stuck in PENDING
**Cause**: Parent tasks not COMPLETED (DAG dependency blocking)  
**Debug**: Check `TaskDependency` table, ensure parent tasks finished  
**Solution**: Scheduler runs every 5s, or manually `python scripts/run_scheduler_once.py`

### Import Errors
**Symptom**: `ModuleNotFoundError: No module named 'workers.X'`  
**Solution**: 
- Ensure running from project root: `cd /home/swastik/helixAI`
- Use full module paths: `python -m workers.llm_worker.llm_worker`
- Check `__init__.py` files exist (but should be minimal/empty)

## 🧪 Testing Patterns

### Capability Routing Test
```python
# Create task with specific capability
task = await create_task(
    client, workflow_id, 
    task_type="llm",
    capability="llm",  # Routes to helixai:llm
    input_data={"prompt": "test"}
)
```

### DAG Propagation Test
```python
# Parent output automatically injected into child input_data
steps = [
    {"id": 1, "task_type": "dummy", "input_data": {"msg": "root"}},
    {"id": 2, "task_type": "llm", "depends_on": [1], "input_data": {...}}
]
# Child task receives: input_data["parent_outputs"] = {parent_id: parent_output_data}
```

### Verify Workers Registered
```python
resp = await client.get(f"{BASE_URL}/workers")
workers = resp.json()["workers"]
assert len(workers) >= 3  # dummy, llm, tool
```

## 📊 Monitoring

- **Health Check**: `GET /health` (orchestrator)
- **Queue Stats**: `GET /api/v1/queue/stats`
- **Worker Status**: `GET /api/v1/workers`
- **Redis Streams**: `redis-cli XLEN helixai:<capability>`
- **Task Status**: Query `tasks` table in PostgreSQL

## 🎯 Code Conventions

### Database Access
- Use async SQLAlchemy: `AsyncSession` from `AsyncSessionLocal()`
- Models in `orchestrator/db/models.py`
- Always commit: `await session.commit()`

### Task Status Progression
`PENDING` → `QUEUED` → `RUNNING` → `COMPLETED` / `FAILED`

- `PENDING`: Waiting for dependencies
- `QUEUED`: In Redis stream, ready for worker
- `RUNNING`: Worker processing
- `COMPLETED`: Success, output in `output_data`

### Worker Lifecycle
```python
await worker.start()  # Register, connect Redis, start heartbeat
→ worker._process_cycle()  # Pull task, execute, report, ack
→ await worker.shutdown()  # Deregister, disconnect
```

### Parent Context Propagation
LLM workers automatically inject parent outputs into prompts (see `llm_worker.py:45-60`). Tool/RAG workers can access via `input_data["parent_outputs"]`.

## 🔗 Key Files Reference

- **Routing Logic**: `orchestrator/core/scheduler/scheduler.py` (capability→stream mapping)
- **Stream Operations**: `orchestrator/messaging/redis_queue.py` (push/pull/ack)
- **Base Worker**: `workers/base/worker.py` (consumption loop, registration, heartbeat)
- **Database Models**: `orchestrator/db/models.py` (Workflow, Task, TaskDependency, Worker)
- **Settings**: `config/settings.py` (environment variables)
- **Test Suite**: `scripts/test_all_auto.py` (reference for workflows)

## 📚 Next Steps (Roadmap)

Current phase: **LLM Integration** (see `ROADMAP.md`)
- Replace mock LLM worker with real Ollama/OpenAI client
- Add RAG worker with vector DB (Qdrant)
- Implement real tool execution (calculator, web_search, etc.)
- Add Prometheus metrics + Grafana dashboards

See `WORKERS_GUIDE.md` for detailed worker development guide.
