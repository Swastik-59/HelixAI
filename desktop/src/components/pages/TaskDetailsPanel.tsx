/**
 * Task Details Panel
 */

import { useTask } from '@/hooks'

interface TaskDetailsPanelProps {
  taskId: string
  onClose: () => void
}

export function TaskDetailsPanel({ taskId, onClose }: TaskDetailsPanelProps) {
  const { data: task, isLoading, error } = useTask(taskId)

  const inputData = task?.input_data || {}
  const outputData = task?.output_data || {}
  const llmRole = getString(inputData, 'llm_role') || getString(inputData, 'role')
  const modelRole = getString(outputData, 'model_role') || llmRole
  const modelSlot = getString(outputData, 'model_slot')
  const modelName = getString(outputData, 'model_name')
  const requestedModel = getString(outputData, 'requested_model')
  const usedModel = getString(outputData, 'model')
  const provider = getString(outputData, 'provider')

  if (isLoading) {
    return (
      <div className="w-96 border-l border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4">
        <div className="animate-pulse space-y-4">
          <div className="h-6 bg-gray-200 dark:bg-gray-700 rounded" />
          <div className="h-4 bg-gray-200 dark:bg-gray-700 rounded w-3/4" />
          <div className="h-32 bg-gray-200 dark:bg-gray-700 rounded" />
        </div>
      </div>
    )
  }

  if (error || !task) {
    return (
      <div className="w-96 border-l border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4">
        <p className="text-red-500">Failed to load task</p>
        <button onClick={onClose} className="mt-2 text-blue-500 hover:underline">
          Close
        </button>
      </div>
    )
  }

  return (
    <div className="w-96 border-l border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 flex flex-col">
      {/* Header */}
      <div className="p-4 border-b border-gray-200 dark:border-gray-700 flex justify-between items-center">
        <h3 className="font-semibold text-gray-800 dark:text-white">Task Details</h3>
        <button
          onClick={onClose}
          className="p-1 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"
        >
          <svg className="w-5 h-5 text-gray-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {/* Basic Info */}
        <Section title="Basic Info">
          <InfoRow label="ID" value={task.id} mono />
          <InfoRow label="Type" value={task.task_type} />
          <InfoRow label="Name" value={task.name || '-'} />
          <InfoRow label="Status" value={<StatusBadge status={task.status} />} />
          {task.required_capability && (
            <InfoRow label="Capability" value={task.required_capability} />
          )}
        </Section>

        {/* Timing */}
        <Section title="Timing">
          <InfoRow label="Created" value={formatDate(task.created_at)} />
          {task.started_at && <InfoRow label="Started" value={formatDate(task.started_at)} />}
          {task.completed_at && <InfoRow label="Completed" value={formatDate(task.completed_at)} />}
          {task.started_at && task.completed_at && (
            <InfoRow label="Duration" value={formatDuration(task.started_at, task.completed_at)} />
          )}
        </Section>

        {/* Worker */}
        {task.assigned_worker_id && (
          <Section title="Worker">
            <InfoRow label="Worker ID" value={task.assigned_worker_id.slice(0, 8) + '...'} mono />
          </Section>
        )}

        {/* LLM Routing */}
        {task.task_type === 'llm' && (usedModel || requestedModel || modelSlot || modelRole) && (
          <Section title="LLM Routing">
            {modelRole && <InfoRow label="Role" value={modelRole} />}
            {modelSlot && <InfoRow label="Slot" value={modelSlot} />}
            {modelName && <InfoRow label="Name" value={modelName} />}
            {requestedModel && <InfoRow label="Requested" value={requestedModel} mono />}
            {usedModel && <InfoRow label="Used" value={usedModel} mono />}
            {provider && <InfoRow label="Provider" value={provider} />}
          </Section>
        )}

        {/* Input Data */}
        <Section title="Input Data">
          <JsonViewer data={inputData} />
        </Section>

        {/* Output Data / Error */}
        {task.status === 'COMPLETED' && task.output_data && (
          <Section title="Output Data">
            <JsonViewer data={outputData} />
          </Section>
        )}

        {task.status === 'FAILED' && task.error && (
          <Section title="Error">
            <div className="bg-red-50 dark:bg-red-900/20 text-red-700 dark:text-red-400 p-3 rounded text-sm font-mono">
              {task.error}
            </div>
          </Section>
        )}

        {/* Result (raw) */}
        {task.result && (
          <Section title="Raw Result">
            <JsonViewer data={task.result} />
          </Section>
        )}
      </div>
    </div>
  )
}

// Helper Components

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="text-sm font-medium text-gray-500 dark:text-gray-400 mb-2">{title}</h4>
      <div className="space-y-2">{children}</div>
    </div>
  )
}

function InfoRow({
  label,
  value,
  mono = false,
}: {
  label: string
  value: React.ReactNode
  mono?: boolean
}) {
  return (
    <div className="flex justify-between text-sm">
      <span className="text-gray-500 dark:text-gray-400">{label}</span>
      <span className={`text-gray-800 dark:text-gray-200 ${mono ? 'font-mono text-xs' : ''}`}>
        {value}
      </span>
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const colors: Record<string, string> = {
    PENDING: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-300',
    QUEUED: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-300',
    RUNNING: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
    COMPLETED: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300',
    FAILED: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
  }

  return (
    <span className={`px-2 py-0.5 rounded text-xs font-medium ${colors[status] || colors.PENDING}`}>
      {status}
    </span>
  )
}

function JsonViewer({ data }: { data: unknown }) {
  return (
    <pre className="bg-gray-50 dark:bg-gray-900 p-3 rounded text-xs font-mono overflow-x-auto text-gray-700 dark:text-gray-300 max-h-48 overflow-y-auto">
      {JSON.stringify(data, null, 2)}
    </pre>
  )
}

function getString(data: Record<string, unknown>, key: string): string | undefined {
  const value = data[key]
  return typeof value === 'string' ? value : undefined
}

function formatDate(dateStr: string): string {
  return new Date(dateStr).toLocaleString()
}

function formatDuration(start: string, end: string): string {
  const ms = new Date(end).getTime() - new Date(start).getTime()
  if (ms < 1000) return `${ms}ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(2)}s`
  return `${(ms / 60000).toFixed(2)}m`
}

export default TaskDetailsPanel
