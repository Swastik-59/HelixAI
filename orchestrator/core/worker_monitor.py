import asyncio
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import select, update, delete
import uuid

from config.settings import settings
from orchestrator.db.models import Worker, Task, WorkerStatus, TaskStatus


class WorkerMonitor:
    """Background task to monitor worker health"""
    
    def __init__(self):
        self.engine = create_async_engine(settings.database_url, echo=False)
        self.async_session = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False
        )
        self.is_running = False
        self.check_interval = 15  # Check every 15 seconds
        self.heartbeat_timeout = 30  # Mark dead after 30 seconds
        self.dead_cleanup_timeout = 60  # Delete dead workers after 60 seconds
    
    async def start(self):
        """Start monitoring loop"""
        self.is_running = True
        print("🔍 Worker monitor started")
        
        while self.is_running:
            try:
                await self._check_worker_health()
                await self._cleanup_dead_workers()
                await asyncio.sleep(self.check_interval)
            except Exception as e:
                print(f"❌ Error in worker monitor: {e}")
                await asyncio.sleep(5)
    
    async def stop(self):
        """Stop monitoring loop"""
        self.is_running = False
        await self.engine.dispose()
        print("🛑 Worker monitor stopped")
    
    async def _check_worker_health(self):
        """Check all workers and mark dead ones"""
        async with self.async_session() as session:
            threshold = datetime.utcnow() - timedelta(seconds=self.heartbeat_timeout)
            
            # Find workers that haven't sent heartbeat recently
            result = await session.execute(
                select(Worker).where(
                    Worker.last_heartbeat < threshold,
                    Worker.status != WorkerStatus.DEAD
                )
            )
            stale_workers = result.scalars().all()
            
            if stale_workers:
                print(f"\n⚠️  Found {len(stale_workers)} stale workers")
            
            for worker in stale_workers:
                print(f"💀 Marking worker {worker.worker_id} as DEAD (last seen: {worker.last_heartbeat})")
                
                # Mark worker as dead
                worker.status = WorkerStatus.DEAD
                
                # Handle orphaned task
                if worker.current_task_id:
                    await self._handle_orphaned_task(session, worker.current_task_id, worker.worker_id)
                
                await session.commit()
    
    async def _cleanup_dead_workers(self):
        """Delete workers that have been dead for too long"""
        async with self.async_session() as session:
            cleanup_threshold = datetime.utcnow() - timedelta(seconds=self.dead_cleanup_timeout)
            
            # Find dead workers that haven't had a heartbeat for cleanup_timeout
            result = await session.execute(
                select(Worker).where(
                    Worker.status == WorkerStatus.DEAD,
                    Worker.last_heartbeat < cleanup_threshold
                )
            )
            dead_workers = result.scalars().all()
            
            if dead_workers:
                print(f"\n🧹 Cleaning up {len(dead_workers)} dead worker(s)")
                
                for worker in dead_workers:
                    print(f"🗑️  Deleting dead worker: {worker.worker_id} ({worker.worker_type})")
                    await session.delete(worker)
                
                await session.commit()
    
    async def _handle_orphaned_task(self, session: AsyncSession, task_id: uuid.UUID, worker_id: str):
        """Handle task that was being processed by dead worker"""
        result = await session.execute(
            select(Task).where(Task.id == task_id)
        )
        task = result.scalar_one_or_none()
        
        if not task:
            return
        
        # Only handle if task is still running
        if task.status == TaskStatus.RUNNING:
            task.retry_count += 1
            max_retries = 3
            
            if task.retry_count > max_retries:
                # Too many retries - mark as failed
                print(f"❌ Task {task_id} exceeded max retries ({max_retries}), marking as FAILED")
                task.status = TaskStatus.FAILED
                task.error = f"Worker {worker_id} died during execution (exceeded {max_retries} retries)"
                task.assigned_worker_id = None
            else:
                # Set back to PENDING so scheduler can re-queue it
                print(f"🔄 Re-queuing orphaned task {task_id} from dead worker {worker_id} (retry {task.retry_count}/{max_retries})")
                task.status = TaskStatus.PENDING
                task.assigned_worker_id = None
                task.error = f"Worker {worker_id} died during execution (retry {task.retry_count})"


# Global monitor instance
worker_monitor = WorkerMonitor()