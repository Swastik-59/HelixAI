/**
 * Custom Task Node for React Flow
 */

import { memo } from 'react'
import { Handle, Position, NodeProps } from 'reactflow'
import type { Task } from '@/types'

interface TaskNodeData {
  task: Task
  isSelected: boolean
  isDimmed?: boolean
}

// Task type icons (emoji for simplicity, could use proper icons)
const taskIcons: Record<string, string> = {
  dummy: '🎯',
  llm: '🤖',
  tool: '🔧',
  rag: '📚',
}

// Status colors
const statusColors: Record<Task['status'], string> = {
  PENDING: 'bg-gray-100 border-gray-300 dark:bg-gray-700 dark:border-gray-600',
  QUEUED: 'bg-yellow-50 border-yellow-300 dark:bg-yellow-900/30 dark:border-yellow-700',
  RUNNING: 'bg-blue-50 border-blue-400 dark:bg-blue-900/30 dark:border-blue-600',
  COMPLETED: 'bg-green-50 border-green-400 dark:bg-green-900/30 dark:border-green-600',
  FAILED: 'bg-red-50 border-red-400 dark:bg-red-900/30 dark:border-red-600',
}

const statusTextColors: Record<Task['status'], string> = {
  PENDING: 'text-gray-600 dark:text-gray-400',
  QUEUED: 'text-yellow-700 dark:text-yellow-400',
  RUNNING: 'text-blue-700 dark:text-blue-400',
  COMPLETED: 'text-green-700 dark:text-green-400',
  FAILED: 'text-red-700 dark:text-red-400',
}

function TaskNodeComponent({ data }: NodeProps<TaskNodeData>) {
  const { task, isSelected, isDimmed } = data
  const icon = taskIcons[task.task_type] || '📋'

  const inputData = (task.input_data || {}) as Record<string, unknown>
  const outputData = (task.output_data || {}) as Record<string, unknown>

  const llmRole = getString(inputData, 'llm_role') || getString(inputData, 'role')
  const modelRole = getString(outputData, 'model_role') || llmRole
  const modelSlot = getString(outputData, 'model_slot')
  const modelName = getString(outputData, 'model_name')
  const requestedModel = getString(outputData, 'requested_model')
  const usedModel = getString(outputData, 'model')

  // Calculate duration if completed
  let duration = ''
  if (task.started_at && task.completed_at) {
    const start = new Date(task.started_at).getTime()
    const end = new Date(task.completed_at).getTime()
    const ms = end - start
    if (ms < 1000) {
      duration = `${ms}ms`
    } else if (ms < 60000) {
      duration = `${(ms / 1000).toFixed(1)}s`
    } else {
      duration = `${(ms / 60000).toFixed(1)}m`
    }
  }

  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        className="!bg-gray-400 !w-3 !h-3"
      />
      
      <div
        className={`
          px-4 py-3 rounded-lg border-2 shadow-sm
          transition-all duration-200
          min-w-[180px] max-w-[220px]
          ${statusColors[task.status]}
          ${isSelected ? 'ring-2 ring-blue-500 ring-offset-2 dark:ring-offset-gray-900' : ''}
          ${task.status === 'RUNNING' ? 'animate-pulse' : ''}
          ${isDimmed ? 'opacity-40 saturate-50' : ''}
        `}
      >
        {/* Header */}
        <div className="flex items-center gap-2 mb-1">
          <span className="text-lg">{icon}</span>
          <span className="font-medium text-gray-800 dark:text-gray-200 truncate">
            {task.name || task.task_type}
          </span>
        </div>

        {/* Routing badges (LLM only) */}
        {task.task_type === 'llm' && (modelRole || modelSlot || usedModel || requestedModel || modelName) && (
          <div className="flex flex-wrap gap-1 mb-1">
            {modelRole && (
              <span className="px-1.5 py-0.5 rounded border border-gray-200 dark:border-gray-700 bg-white/60 dark:bg-gray-800/60 text-[10px] text-gray-600 dark:text-gray-300">
                {modelRole}
                {modelSlot ? ` · ${modelSlot}` : ''}
              </span>
            )}
            {modelName && (
              <span className="px-1.5 py-0.5 rounded border border-gray-200 dark:border-gray-700 bg-white/60 dark:bg-gray-800/60 text-[10px] text-gray-600 dark:text-gray-300 truncate max-w-[140px]">
                {modelName}
              </span>
            )}
            {!modelName && (usedModel || requestedModel) && (
              <span className="px-1.5 py-0.5 rounded border border-gray-200 dark:border-gray-700 bg-white/60 dark:bg-gray-800/60 text-[10px] text-gray-600 dark:text-gray-300 font-mono truncate max-w-[140px]">
                {usedModel || requestedModel}
              </span>
            )}
          </div>
        )}

        {/* Status */}
        <div className="flex items-center justify-between text-xs">
          <span className={`font-medium ${statusTextColors[task.status]}`}>
            {task.status}
          </span>
          {duration && (
            <span className="text-gray-500 dark:text-gray-400">{duration}</span>
          )}
        </div>

        {/* Task ID (truncated) */}
        <div className="text-[10px] text-gray-400 dark:text-gray-500 mt-1 font-mono truncate">
          {task.id.slice(0, 8)}...
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="!bg-gray-400 !w-3 !h-3"
      />
    </>
  )
}

function getString(data: Record<string, unknown>, key: string): string | undefined {
  const value = data[key]
  return typeof value === 'string' ? value : undefined
}

export const TaskNode = memo(TaskNodeComponent)
export default TaskNode
