/**
 * Workflows Page - Read-only workflow viewer with checkpoint support
 * Users cannot manually create/delete workflows - they are auto-generated from chat
 */

import { useMemo, useState } from 'react'
import { useWorkflows, useWorkflow, useTasks } from '@/hooks'
import { useAppStore } from '@/stores'
import { WorkflowDAG } from '@/components/dag'
import { TaskDetailsPanel } from './TaskDetailsPanel'
import { api } from '@/api'

interface Checkpoint {
  id: string
  workflow_id: string
  reason: string
  description?: string
  workflow_status: string
  last_completed_step?: number
  created_at: string
}

export function WorkflowsPage() {
  const { selectedWorkflowId, setSelectedWorkflow, selectedTaskId, setSelectedTask } = useAppStore()
  const { data: workflows, isLoading: workflowsLoading } = useWorkflows()
  const { data: workflow, refetch: refetchWorkflow } = useWorkflow(selectedWorkflowId || '')
  const { data: tasks, refetch: refetchTasks } = useTasks(selectedWorkflowId || undefined)
  
  const [showCheckpoints, setShowCheckpoints] = useState(false)
  const [checkpoints, setCheckpoints] = useState<Checkpoint[]>([])
  const [checkpointsLoading, setCheckpointsLoading] = useState(false)
  const [statusFilters, setStatusFilters] = useState<Set<string>>(new Set(['COMPLETED', 'RUNNING', 'FAILED', 'PENDING', 'QUEUED']))

  const taskStats = useMemo(() => {
    const total = tasks?.length || 0
    const completed = tasks?.filter((t) => t.status === 'COMPLETED').length || 0
    const running = tasks?.filter((t) => t.status === 'RUNNING').length || 0
    const failed = tasks?.filter((t) => t.status === 'FAILED').length || 0
    const queued = tasks?.filter((t) => t.status === 'QUEUED' || t.status === 'PENDING').length || 0
    return { total, completed, running, failed, queued }
  }, [tasks])

  const toggleFilter = (status: string) => {
    setStatusFilters((prev) => {
      const next = new Set(prev)
      if (next.has(status)) {
        next.delete(status)
      } else {
        next.add(status)
      }
      // Avoid empty filter — default back to all
      if (next.size === 0) {
        return new Set(['COMPLETED', 'RUNNING', 'FAILED', 'PENDING', 'QUEUED'])
      }
      return next
    })
  }

  const toggleQueuedPending = () => {
    setStatusFilters((prev) => {
      const next = new Set(prev)
      const hasEither = next.has('QUEUED') || next.has('PENDING')
      if (hasEither) {
        next.delete('QUEUED')
        next.delete('PENDING')
      } else {
        next.add('QUEUED')
        next.add('PENDING')
      }
      if (next.size === 0) {
        return new Set(['COMPLETED', 'RUNNING', 'FAILED', 'PENDING', 'QUEUED'])
      }
      return next
    })
  }

  const loadCheckpoints = async () => {
    if (!selectedWorkflowId) return
    setCheckpointsLoading(true)
    try {
      const data = await api.getWorkflowCheckpoints(selectedWorkflowId)
      setCheckpoints(data.checkpoints)
    } catch (err) {
      console.error('Failed to load checkpoints:', err)
    } finally {
      setCheckpointsLoading(false)
    }
  }

  const handleCreateCheckpoint = async () => {
    if (!selectedWorkflowId) return
    try {
      await api.createCheckpoint(selectedWorkflowId, 'manual', 'Manual checkpoint')
      loadCheckpoints()
    } catch (err) {
      console.error('Failed to create checkpoint:', err)
    }
  }

  const handleRestoreCheckpoint = async (checkpointId: string) => {
    if (!confirm('Restore workflow to this checkpoint? This will reset failed tasks.')) return
    try {
      await api.restoreCheckpoint(checkpointId, true)
      refetchWorkflow()
      refetchTasks()
      loadCheckpoints()
    } catch (err) {
      console.error('Failed to restore checkpoint:', err)
    }
  }

  const handleDeleteCheckpoint = async (checkpointId: string) => {
    if (!confirm('Delete this checkpoint?')) return
    try {
      await api.deleteCheckpoint(checkpointId)
      loadCheckpoints()
    } catch (err) {
      console.error('Failed to delete checkpoint:', err)
    }
  }

  const toggleCheckpoints = () => {
    if (!showCheckpoints && selectedWorkflowId) {
      loadCheckpoints()
    }
    setShowCheckpoints(!showCheckpoints)
  }

  const formatDate = (dateStr: string) => {
    return new Date(dateStr).toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  return (
    <div className="flex h-full bg-gradient-to-br from-[#0d1224] via-[#0b1120] to-[#0a0f1c] text-slate-100">
      {/* Workflow List */}
      <div className="w-80 border-r border-slate-800/70 flex flex-col bg-slate-900/60 backdrop-blur-xl">
        <div className="p-4 border-b border-slate-800/70">
          <h3 className="font-semibold text-slate-50">Workflows</h3>
          <p className="text-xs text-slate-400 mt-1">Auto-generated from your chats</p>
        </div>

        <div className="flex-1 overflow-y-auto">
          {workflowsLoading ? (
            <div className="p-4 text-center text-slate-400">Loading...</div>
          ) : workflows?.length === 0 ? (
            <div className="p-8 text-center">
              <div className="text-4xl mb-3">💬</div>
              <p className="text-slate-400 text-sm">
                No workflows yet. Start chatting to create workflows automatically!
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-800/70">
              {workflows?.map((wf) => (
                <div
                  key={wf.id}
                  onClick={() => setSelectedWorkflow(wf.id)}
                  className={`
                    p-4 cursor-pointer transition-all duration-200
                    ${
                      selectedWorkflowId === wf.id
                        ? 'bg-gradient-to-r from-indigo-500/20 via-sky-500/10 to-transparent border-l-4 border-indigo-400 shadow-inner'
                        : 'hover:bg-slate-800/60 border-l-4 border-transparent'
                    }
                  `}
                >
                  <div className="flex items-center justify-between mb-1">
                    <h4 className="font-medium text-slate-50 truncate text-sm">
                      {wf.name}
                    </h4>
                    <StatusBadge status={wf.status} />
                  </div>
                  <p className="text-xs text-slate-400">
                    {wf.task_count || 0} tasks • {wf.completed_count || 0} done
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 flex flex-col">
        {selectedWorkflowId && workflow ? (
          <>
            {/* Workflow Header */}
            <div className="p-5 border-b border-slate-800/70 bg-slate-900/70 backdrop-blur">
              <div className="flex items-center justify-between">
                <div>
                  <div className="flex items-center gap-3">
                    <h3 className="font-semibold text-slate-50">
                      {workflow.name}
                    </h3>
                    <StatusBadge status={workflow.status} />
                  </div>
                  <p className="text-sm text-slate-400 mt-1">
                    {workflow.description || 'Workflow visualization'}
                  </p>
                </div>
                {/* Checkpoint Controls */}
                <div className="flex items-center gap-2">
                  <button
                    onClick={handleCreateCheckpoint}
                    className="px-3 py-1.5 text-sm bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-200 rounded-lg font-medium transition-colors flex items-center gap-1 border border-emerald-500/30"
                  >
                    📸 Save
                  </button>
                  <button
                    onClick={toggleCheckpoints}
                    className={`px-3 py-1.5 text-sm rounded-lg font-medium transition-colors flex items-center gap-1 ${
                      showCheckpoints
                        ? 'bg-indigo-500 text-white shadow-lg shadow-indigo-900/40'
                        : 'bg-slate-800/70 hover:bg-slate-700 text-slate-100 border border-slate-700'
                    }`}
                  >
                    🕐 Checkpoints
                  </button>
                </div>
              </div>
              
              {/* Checkpoints Panel */}
              {showCheckpoints && (
                <div className="mt-4 p-3 bg-slate-900/70 rounded-lg border border-slate-800">
                  <h4 className="font-medium text-sm text-slate-200 mb-2">
                    Saved Checkpoints
                  </h4>
                  {checkpointsLoading ? (
                    <div className="text-sm text-slate-400">Loading...</div>
                  ) : checkpoints.length === 0 ? (
                    <div className="text-sm text-slate-400">
                      No checkpoints yet. Click "Save" to create one.
                    </div>
                  ) : (
                    <div className="space-y-2 max-h-40 overflow-y-auto">
                      {checkpoints.map((cp) => (
                        <div
                          key={cp.id}
                          className="flex items-center justify-between p-2 bg-slate-800/80 rounded border border-slate-700"
                        >
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="text-xs px-2 py-0.5 rounded bg-slate-700 text-slate-200">
                                {cp.reason}
                              </span>
                              <span className="text-xs text-slate-400">
                                Step {cp.last_completed_step || 0}
                              </span>
                            </div>
                            <p className="text-xs text-slate-400 mt-1">
                              {formatDate(cp.created_at)}
                            </p>
                          </div>
                          <div className="flex items-center gap-1 ml-2">
                            <button
                              onClick={() => handleRestoreCheckpoint(cp.id)}
                              className="p-1 text-indigo-300 hover:bg-indigo-900/40 rounded"
                              title="Restore to this checkpoint"
                            >
                              🔄
                            </button>
                            <button
                              onClick={() => handleDeleteCheckpoint(cp.id)}
                              className="p-1 text-red-400 hover:bg-red-900/40 rounded"
                              title="Delete checkpoint"
                            >
                              🗑️
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* DAG Visualization */}
            <div className="flex-1 relative p-4">
              <div className="flex items-center flex-wrap gap-3 mb-3 text-sm text-slate-300">
                <div className="px-3 py-2 rounded-lg bg-slate-900/70 border border-slate-800 shadow-inner shadow-black/30 flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-indigo-400" />
                  <span>{taskStats.total} tasks</span>
                </div>
                <button
                  onClick={() => toggleFilter('COMPLETED')}
                  className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 transition-colors ${
                    statusFilters.has('COMPLETED')
                      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-200'
                      : 'bg-slate-900/70 border-slate-800 text-slate-400'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full bg-emerald-400" />
                  <span>{taskStats.completed} done</span>
                </button>
                <button
                  onClick={() => toggleFilter('RUNNING')}
                  className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 transition-colors ${
                    statusFilters.has('RUNNING')
                      ? 'bg-blue-500/15 border-blue-500/40 text-blue-200'
                      : 'bg-slate-900/70 border-slate-800 text-slate-400'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full bg-blue-400" />
                  <span>{taskStats.running} running</span>
                </button>
                <button
                  onClick={toggleQueuedPending}
                  className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 transition-colors ${
                    statusFilters.has('QUEUED') || statusFilters.has('PENDING')
                      ? 'bg-amber-500/15 border-amber-500/40 text-amber-200'
                      : 'bg-slate-900/70 border-slate-800 text-slate-400'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full bg-amber-400" />
                  <span>{taskStats.queued} queued</span>
                </button>
                <button
                  onClick={() => toggleFilter('FAILED')}
                  className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 transition-colors ${
                    statusFilters.has('FAILED')
                      ? 'bg-red-500/15 border-red-500/40 text-red-200'
                      : 'bg-slate-900/70 border-slate-800 text-slate-400'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full bg-red-400" />
                  <span>{taskStats.failed} failed</span>
                </button>
              </div>
              <WorkflowDAG
                tasks={tasks || []}
                selectedTaskId={selectedTaskId}
                onSelectTask={setSelectedTask}
                highlightStatuses={Array.from(statusFilters)}
                className="rounded-xl border border-slate-800 bg-slate-950/60 shadow-2xl shadow-black/40"
              />
            </div>
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center">
            <div className="text-center">
              <div className="w-16 h-16 rounded-full bg-gradient-to-br from-violet-500 to-indigo-600 flex items-center justify-center mx-auto mb-4">
                <span className="text-2xl">🔀</span>
              </div>
              <h3 className="text-lg font-medium text-gray-800 dark:text-white mb-2">Workflow Viewer</h3>
              <p className="text-gray-500 dark:text-gray-400 text-sm max-w-xs">
                Select a workflow to view its task DAG and execution details
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Task Details Panel */}
      {selectedTaskId && (
        <TaskDetailsPanel
          taskId={selectedTaskId}
          onClose={() => setSelectedTask(null)}
        />
      )}
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const config: Record<string, { bg: string; text: string; icon: string }> = {
    PENDING: { bg: 'bg-gray-100 dark:bg-gray-700', text: 'text-gray-600 dark:text-gray-300', icon: '⏳' },
    RUNNING: { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-600 dark:text-blue-300', icon: '🔄' },
    COMPLETED: { bg: 'bg-emerald-100 dark:bg-emerald-900/30', text: 'text-emerald-600 dark:text-emerald-300', icon: '✓' },
    FAILED: { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-600 dark:text-red-300', icon: '✗' },
    CANCELLED: { bg: 'bg-amber-100 dark:bg-amber-900/30', text: 'text-amber-600 dark:text-amber-300', icon: '⚠' },
  }

  const { bg, text, icon } = config[status] || config.PENDING

  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${bg} ${text}`}>
      <span>{icon}</span>
      {status}
    </span>
  )
}

export default WorkflowsPage
