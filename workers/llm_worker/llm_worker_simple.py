"""
Simple LLM Worker with mock responses (no external LLM required)
Use this for testing when you don't have Ollama/OpenAI configured
"""
import asyncio
from typing import Dict, Any
from workers.base.worker import BaseWorker


class SimpleLLMWorker(BaseWorker):
    def __init__(self):
        super().__init__(worker_type="llm", capabilities=["llm"])
        print("🧠 Simple LLM Worker initialized (mock mode)")
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute LLM task with mock response"""
        print("🧠 Executing LLM task (mock)...")
        
        input_data = task_data.get("input_data", {})
        prompt = input_data.get("prompt", "No prompt provided")
        
        # Simulate LLM processing
        await asyncio.sleep(1)
        
        # Generate mock response
        mock_response = f"Mock LLM response to: {prompt[:50]}..."
        
        return {
            "status": "success",
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "output_data": {
                "text": mock_response,
                "prompt": prompt,
                "model": "mock-model",
                "tokens": {"prompt": len(prompt.split()), "completion": len(mock_response.split())}
            }
        }


if __name__ == "__main__":
    asyncio.run(SimpleLLMWorker().start())
