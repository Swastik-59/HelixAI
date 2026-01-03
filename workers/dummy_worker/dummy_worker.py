"""
Simple Dummy Worker for testing
Executes tasks with simulated work
"""
import asyncio
from typing import Dict, Any
from workers.base.worker import BaseWorker


class DummyWorker(BaseWorker):
    def __init__(self):
        super().__init__(worker_type="dummy", capabilities=["dummy"])
        print("🔧 Dummy Worker initialized")
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute dummy task with simulated work"""
        print("🔧 Executing dummy task...")
        
        input_data = task_data.get("input_data", {})
        
        # Simulate some work
        delay = input_data.get("delay", 0.5)
        await asyncio.sleep(delay)
        
        # Return simple result
        return {
            "status": "success",
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "output_data": {
                "message": "Dummy task completed",
                "echo": input_data,
                "delay": delay
            }
        }


if __name__ == "__main__":
    asyncio.run(DummyWorker().start())
