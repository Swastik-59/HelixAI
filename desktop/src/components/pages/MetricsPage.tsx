/**
 * MetricsPage - System Metrics Dashboard
 * 
 * Displays real-time metrics from the HelixAI orchestrator.
 */

import { useState, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/api'

interface MetricCard {
  label: string
  value: string | number
  icon: string
  color: string
}

interface WorkerInfo {
  worker_id: string
  worker_type: string
  status: string
  last_heartbeat: string | null
  total_tasks_completed: number
  total_tasks_failed: number
}

export function MetricsPage() {
  const [refreshKey, setRefreshKey] = useState(0)

  // Auto-refresh every 5 seconds
  useEffect(() => {
    const interval = setInterval(() => {
      setRefreshKey(k => k + 1)
    }, 5000)
    return () => clearInterval(interval)
  }, [])

  // Fetch workers
  const { data: workersData } = useQuery({
    queryKey: ['workers', refreshKey],
    queryFn: async () => {
      const response = await api.getWorkers()
      return response
    },
    refetchInterval: 5000,
  })

  // Fetch queue stats
  const { data: queueStats } = useQuery({
    queryKey: ['queueStats', refreshKey],
    queryFn: async () => {
      try {
        const response = await api.getQueueStats()
        return response
      } catch {
        return null
      }
    },
    refetchInterval: 5000,
  })

  // Fetch workflows for task stats
  const { data: workflowsData } = useQuery({
    queryKey: ['workflows', refreshKey],
    queryFn: async () => {
      const response = await api.getWorkflows()
      return response
    },
    refetchInterval: 5000,
  })

  const workers = workersData || []
  const workflows = workflowsData || []

  // Calculate stats
  const activeWorkers = workers.filter((w: WorkerInfo) => w.status !== 'DEAD').length
  const totalWorkers = workers.length
  const totalTasksCompleted = workers.reduce((sum: number, w: WorkerInfo) => sum + (w.total_tasks_completed || 0), 0)
  const totalTasksFailed = workers.reduce((sum: number, w: WorkerInfo) => sum + (w.total_tasks_failed || 0), 0)
  const pendingTasks = queueStats?.status_counts?.PENDING || queueStats?.status_counts?.QUEUED || 0
  const totalWorkflows = workflows.length
  // const completedWorkflows = workflows.filter((w: { status: string }) => w.status === 'COMPLETED').length

  // Calculate LLM stats from workers
  const llmWorkers = workers.filter((w: WorkerInfo) => w.worker_type === 'llm')
  const totalLLMTasks = llmWorkers.reduce((sum: number, w: WorkerInfo) => sum + (w.total_tasks_completed || 0), 0)

  const metricCards: MetricCard[] = [
    { label: 'Active Workers', value: `${activeWorkers}/${totalWorkers}`, icon: '🤖', color: 'bg-blue-500' },
    { label: 'Tasks Completed', value: totalTasksCompleted, icon: '✅', color: 'bg-green-500' },
    { label: 'Tasks Failed', value: totalTasksFailed, icon: '❌', color: 'bg-red-500' },
    { label: 'Pending in Queue', value: pendingTasks, icon: '⏳', color: 'bg-yellow-500' },
    { label: 'LLM Generations', value: totalLLMTasks, icon: '🧠', color: 'bg-pink-500' },
    { label: 'Total Workflows', value: totalWorkflows, icon: '📋', color: 'bg-purple-500' },
  ]

  return (
    <div className="p-6 h-full overflow-auto">
      <div className="max-w-6xl mx-auto">
        <div className="flex items-center justify-between mb-6">
          <h1 className="text-2xl font-bold text-gray-800 dark:text-white">📊 System Metrics</h1>
          <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
            <div className="w-2 h-2 bg-green-500 rounded-full animate-pulse" />
            Auto-refreshing every 5s
          </div>
        </div>

        {/* Metric Cards */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 mb-8">
          {metricCards.map((card, index) => (
            <div
              key={index}
              className="bg-white dark:bg-gray-800 rounded-xl p-4 border border-gray-200 dark:border-gray-700 shadow-sm"
            >
              <div className="flex items-center gap-2 mb-2">
                <span className="text-2xl">{card.icon}</span>
              </div>
              <div className="text-2xl font-bold text-gray-800 dark:text-white">
                {card.value}
              </div>
              <div className="text-sm text-gray-500 dark:text-gray-400">
                {card.label}
              </div>
            </div>
          ))}
        </div>

        {/* Workers Table */}
        <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 shadow-sm mb-8">
          <div className="p-4 border-b border-gray-200 dark:border-gray-700">
            <h2 className="text-lg font-semibold text-gray-800 dark:text-white">🤖 Workers</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-gray-50 dark:bg-gray-900">
                <tr>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Worker ID</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Type</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Status</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Completed</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Failed</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Throughput</th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase">Last Heartbeat</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-gray-700">
                {workers.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-gray-500 dark:text-gray-400">
                      No workers registered
                    </td>
                  </tr>
                ) : (
                  workers.map((worker: WorkerInfo & { stats?: { tasks_per_minute?: number; avg_task_duration?: number } }) => {
                    const throughput = worker.stats?.tasks_per_minute || 0
                    const avgDuration = worker.stats?.avg_task_duration || 0
                    return (
                      <tr key={worker.worker_id} className="hover:bg-gray-50 dark:hover:bg-gray-700/50">
                        <td className="px-4 py-3 text-sm font-mono text-gray-800 dark:text-gray-200">
                          {worker.worker_id.slice(0, 8)}...
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-800 dark:text-gray-200">
                          <span className="px-2 py-1 bg-blue-100 dark:bg-blue-900/30 text-blue-800 dark:text-blue-300 rounded-full text-xs">
                            {worker.worker_type}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-sm">
                          <span className={`px-2 py-1 rounded-full text-xs ${
                            worker.status === 'IDLE' ? 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-300' :
                            worker.status === 'BUSY' ? 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-800 dark:text-yellow-300' :
                            'bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-300'
                          }`}>
                            {worker.status}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-sm text-green-600 dark:text-green-400">
                          {worker.total_tasks_completed || 0}
                        </td>
                        <td className="px-4 py-3 text-sm text-red-600 dark:text-red-400">
                          {worker.total_tasks_failed || 0}
                        </td>
                        <td className="px-4 py-3 text-sm text-blue-600 dark:text-blue-400" title={`Avg duration: ${avgDuration.toFixed(2)}s`}>
                          {throughput > 0 ? `${throughput.toFixed(1)}/min` : '-'}
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                          {worker.last_heartbeat ? new Date(worker.last_heartbeat).toLocaleTimeString() : 'Never'}
                        </td>
                      </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Quick Links */}
        <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 shadow-sm p-4">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-white mb-4">🔗 External Dashboards</h2>
          <div className="flex flex-wrap gap-4">
            <a
              href="http://localhost:8000/docs"
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-2 px-4 py-2 bg-gray-100 dark:bg-gray-700 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors"
            >
              <span>📚</span>
              <span className="text-sm text-gray-800 dark:text-gray-200">API Docs</span>
            </a>
            <a
              href="http://localhost:8000/metrics"
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-2 px-4 py-2 bg-gray-100 dark:bg-gray-700 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors"
            >
              <span>📈</span>
              <span className="text-sm text-gray-800 dark:text-gray-200">Prometheus Metrics</span>
            </a>
            <a
              href="http://localhost:3000"
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-2 px-4 py-2 bg-gray-100 dark:bg-gray-700 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors"
            >
              <span>📊</span>
              <span className="text-sm text-gray-800 dark:text-gray-200">Grafana Dashboard</span>
            </a>
          </div>
        </div>
      </div>
    </div>
  )
}

export default MetricsPage
