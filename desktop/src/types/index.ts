/**
 * HelixAI Type Definitions
 */

// Task status enum
export type TaskStatus = 'PENDING' | 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'FAILED'

// Workflow status
export type WorkflowStatus = 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED'

// Task types
export type TaskType = 'dummy' | 'llm' | 'tool' | 'rag'

// Worker status
export type WorkerStatus = 'IDLE' | 'BUSY' | 'OFFLINE'

// Task interface
export interface Task {
  id: string
  workflow_id: string
  task_type: TaskType
  name?: string
  status: TaskStatus
  input_data: Record<string, unknown>
  output_data?: Record<string, unknown>
  result?: Record<string, unknown>
  error?: string
  required_capability?: string
  assigned_worker_id?: string
  parent_ids?: string[]
  created_at: string
  started_at?: string
  completed_at?: string
  assigned_at?: string
}

// Workflow interface
export interface Workflow {
  id: string
  name: string
  description?: string
  status: WorkflowStatus
  created_at: string
  started_at?: string
  completed_at?: string
  tasks?: Task[]
  task_count?: number
  completed_count?: number
  failed_count?: number
}

// Worker interface
export interface Worker {
  worker_id: string
  worker_type: string
  status: WorkerStatus
  capabilities: {
    task_types: string[]
    max_concurrent: number
    [key: string]: unknown
  }
  current_task_id?: string
  last_heartbeat: string
  total_tasks_completed: number
  total_tasks_failed: number
  registered_at: string
}

// Queue stats
export interface QueueStats {
  total_tasks: number
  status_counts: Record<TaskStatus, number>
  capability_counts?: Record<string, number>
}

// API response types
export interface ApiResponse<T> {
  data: T
  error?: string
}

export interface WorkflowCreateRequest {
  name: string
  description?: string
  steps: WorkflowStep[]
}

export interface WorkflowStep {
  id: number
  task_type: TaskType
  name?: string
  input_data: Record<string, unknown>
  capability?: string
  depends_on?: number[]
}

// DAG Node for React Flow
export interface DAGNode {
  id: string
  type: 'taskNode'
  position: { x: number; y: number }
  data: {
    task: Task
    isSelected: boolean
  }
}

// DAG Edge for React Flow
export interface DAGEdge {
  id: string
  source: string
  target: string
  animated?: boolean
  style?: Record<string, unknown>
}

// WebSocket message types
export interface WSMessage {
  type: 'task_update' | 'workflow_update' | 'worker_update' | 'error'
  payload: unknown
  timestamp: string
}

export interface TaskUpdatePayload {
  task_id: string
  workflow_id: string
  status: TaskStatus
  output_data?: Record<string, unknown>
  error?: string
}

// Settings
export interface AppSettings {
  orchestratorUrl: string
  theme: 'light' | 'dark' | 'system'
  notifications: boolean
  autoRefresh: boolean
  refreshInterval: number
}

// Offline Status
export interface OfflineStatus {
  offline_mode: boolean
  auto_detected: boolean
  force_offline: boolean
  last_network_check: string | null
  features: Record<string, { available: boolean; note: string }>
}

// ==================== Admin API Types ====================

// Repair result from /admin/repair
export interface RepairResult {
  stuck_tasks_fixed: number
  orphaned_tasks_reset: number
  failed_parents_propagated: number
  workflows_updated: number
  errors: string[]
}

// Clear result from /admin/clear-* endpoints
export interface ClearResult {
  workflows_deleted: number
  tasks_deleted: number
  errors: string[]
}

// System stats from /admin/stats
export interface SystemStats {
  workflows: {
    total: number
    by_status: Record<string, number>
  }
  tasks: {
    total: number
    by_status: Record<string, number>
    by_type: Record<string, number>
  }
  workers: {
    total: number
    by_status: Record<string, number>
    by_type: Record<string, number>
  }
  queue: {
    streams: Record<string, number>
    total_pending: number
  }
}

// Dead worker cleanup result
export interface DeadWorkerCleanupResult {
  removed_count: number
  removed_worker_ids: string[]
}

// Queue clear result
export interface QueueClearResult {
  stream: string
  messages_cleared: number
}

// ==================== Multi-Model Discussion Types ====================

// Discussion modes
export type DiscussionMode = 'debate' | 'consensus' | 'review' | 'round_robin' | 'expert_panel'

// Discussion phases
export type DiscussionPhase = 
  | 'initializing'
  | 'generating'
  | 'critiquing'
  | 'synthesizing'
  | 'voting'
  | 'complete'
  | 'stopped'

// Discussion status (for persisted discussions)
export type DiscussionStatus = 
  | 'initializing'
  | 'running'
  | 'stopped'
  | 'completed'
  | 'failed'

// Model participating in discussion
export interface DiscussionModel {
  model: string
  name: string
  role: string
  slot?: string
}

// Single model's response in discussion
export interface ModelResponse {
  model_id: string
  model_name: string
  role: string
  content: string
  reasoning?: string
  confidence: number
  timestamp: string
  tokens_used: number
  phase: DiscussionPhase
}

// A complete discussion turn (all models respond)
export interface DiscussionTurn {
  turn_number: number
  responses: ModelResponse[]
  summary?: string
  consensus_reached: boolean
}

// Complete discussion state
export interface Discussion {
  discussion_id: string
  query: string
  mode: DiscussionMode
  participating_models: DiscussionModel[]
  turns: DiscussionTurn[]
  final_answer?: string
  confidence_scores: Record<string, number>
  phase: DiscussionPhase
  started_at: string
  completed_at?: string
  metadata: Record<string, unknown>
}

// Discussion creation request
export interface CreateDiscussionRequest {
  query: string
  mode?: DiscussionMode
  model_ids?: string[]
  max_turns?: number
  conversation_history?: Array<{ role: string; content: string }>
}

// Discussion creation response
export interface DiscussionResponse {
  discussion_id: string
  status: string
  mode: DiscussionMode
  participating_models: DiscussionModel[]
  message: string
}

// Discussion stream events
export type DiscussionEventType =
  | 'discussion_started'
  | 'phase_changed'
  | 'token'
  | 'model_response'
  | 'turn_completed'
  | 'synthesis_token'
  | 'discussion_completed'
  | 'discussion_stopped'
  | 'error'
  | 'keepalive'
  | 'ping'
  | 'initial_state'

export interface DiscussionEvent {
  type: DiscussionEventType
  timestamp?: string
  // Event-specific data
  discussion?: Discussion
  phase?: DiscussionPhase
  turn?: number
  model_id?: string
  model_name?: string
  role?: string
  token?: string
  response?: ModelResponse
  error?: string
  stopped?: boolean  // For discussion_stopped event
}
