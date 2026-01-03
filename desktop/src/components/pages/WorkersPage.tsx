/**
 * Workers Page
 */

import { useWorkers } from '@/hooks'
import type { Worker } from '@/types'

export function WorkersPage() {
  const { data: workers, isLoading, error } = useWorkers()

  if (isLoading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 bg-gray-200 dark:bg-gray-700 rounded-lg" />
          ))}
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="p-6 text-center">
        <p className="text-red-500">Failed to load workers</p>
      </div>
    )
  }

  return (
    <div className="p-6">
      <div className="mb-6">
        <h2 className="text-xl font-semibold text-gray-800 dark:text-white">
          Active Workers
        </h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          {workers?.length || 0} workers connected
        </p>
      </div>

      {workers?.length === 0 ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">
          <p className="text-4xl mb-4">🤖</p>
          <p>No workers connected</p>
          <p className="text-sm mt-2">Start workers to process tasks</p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {workers?.map((worker) => (
            <WorkerCard key={worker.worker_id} worker={worker} />
          ))}
        </div>
      )}
    </div>
  )
}

function WorkerCard({ worker }: { worker: Worker }) {
  const statusColors = {
    IDLE: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400',
    BUSY: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400',
    OFFLINE: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-400',
  }

  const typeIcons: Record<string, string> = {
    dummy: '🎯',
    llm: '🤖',
    tool: '🔧',
    rag: '📚',
  }

  const lastHeartbeat = new Date(worker.last_heartbeat)
  const heartbeatAge = Date.now() - lastHeartbeat.getTime()
  const isStale = heartbeatAge > 30000 // 30 seconds

  return (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 shadow-sm">
      {/* Header */}
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className="text-2xl">{typeIcons[worker.worker_type] || '🔷'}</span>
          <div>
            <h3 className="font-medium text-gray-800 dark:text-white">
              {worker.worker_type}
            </h3>
            <p className="text-xs text-gray-500 dark:text-gray-400 font-mono">
              {worker.worker_id.slice(0, 8)}...
            </p>
          </div>
        </div>
        <span className={`px-2 py-1 rounded text-xs font-medium ${statusColors[worker.status]}`}>
          {worker.status}
        </span>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 gap-2 text-sm mb-3">
        <div className="bg-gray-50 dark:bg-gray-900 p-2 rounded">
          <p className="text-xs text-gray-500 dark:text-gray-400">Completed</p>
          <p className="font-medium text-green-600 dark:text-green-400">
            {worker.total_tasks_completed}
          </p>
        </div>
        <div className="bg-gray-50 dark:bg-gray-900 p-2 rounded">
          <p className="text-xs text-gray-500 dark:text-gray-400">Failed</p>
          <p className="font-medium text-red-600 dark:text-red-400">
            {worker.total_tasks_failed}
          </p>
        </div>
      </div>

      {/* Performance Metrics */}
      {(worker as any).stats && (
        <div className="grid grid-cols-2 gap-2 text-sm mb-3">
          <div className="bg-blue-50 dark:bg-blue-900/20 p-2 rounded">
            <p className="text-xs text-gray-500 dark:text-gray-400">Throughput</p>
            <p className="font-medium text-blue-600 dark:text-blue-400">
              {((worker as any).stats.tasks_per_minute || 0).toFixed(1)}/min
            </p>
          </div>
          <div className="bg-purple-50 dark:bg-purple-900/20 p-2 rounded">
            <p className="text-xs text-gray-500 dark:text-gray-400">Avg Duration</p>
            <p className="font-medium text-purple-600 dark:text-purple-400">
              {((worker as any).stats.avg_task_duration || 0).toFixed(2)}s
            </p>
          </div>
        </div>
      )}

      {/* Capabilities */}
      <div className="mb-3">
        <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">Capabilities</p>
        <div className="flex flex-wrap gap-1">
          {worker.capabilities.task_types?.map((cap) => (
            <span
              key={cap}
              className="px-2 py-0.5 bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300 text-xs rounded"
            >
              {cap}
            </span>
          ))}
        </div>
      </div>

      {/* Current Task */}
      {worker.current_task_id && (
        <div className="mb-3">
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-1">Current Task</p>
          <p className="text-xs font-mono text-blue-600 dark:text-blue-400">
            {worker.current_task_id.slice(0, 12)}...
          </p>
        </div>
      )}

      {/* Heartbeat */}
      <div className="flex items-center justify-between text-xs text-gray-500 dark:text-gray-400 border-t border-gray-100 dark:border-gray-700 pt-3">
        <span>Last heartbeat</span>
        <span className={isStale ? 'text-yellow-500' : ''}>
          {formatTimeAgo(worker.last_heartbeat)}
        </span>
      </div>
    </div>
  )
}

function formatTimeAgo(dateStr: string): string {
  const seconds = Math.floor((Date.now() - new Date(dateStr).getTime()) / 1000)
  if (seconds < 5) return 'just now'
  if (seconds < 60) return `${seconds}s ago`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`
  return `${Math.floor(seconds / 3600)}h ago`
}

export default WorkersPage
