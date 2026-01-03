/**
 * HelixAI API Client
 * 
 * Handles all communication with the HelixAI orchestrator backend.
 */

import axios, { AxiosInstance, AxiosError } from 'axios'
import type { 
  Workflow, 
  Task, 
  Worker, 
  QueueStats, 
  WorkflowCreateRequest,
  ApiResponse,
  RepairResult,
  ClearResult,
  SystemStats,
  DeadWorkerCleanupResult,
  QueueClearResult,
} from '@/types'

class HelixAPIClient {
  private client: AxiosInstance
  private baseUrl: string

  constructor() {
    // In development with Vite, use relative URLs to leverage the proxy
    // In production Electron, use the full URL
    const isDev = import.meta.env.DEV
    this.baseUrl = isDev ? '' : 'http://localhost:8000'

    this.client = axios.create({
      baseURL: `${this.baseUrl}/api/v1`,
      timeout: 30000,
      headers: {
        'Content-Type': 'application/json',
      },
      withCredentials: false,
    })

    // Response interceptor for error handling
    this.client.interceptors.response.use(
      (response) => response,
      (error: AxiosError) => {
        console.error('API Error:', error.response?.data || error.message)
        return Promise.reject(error)
      }
    )
  }

  /**
   * Update base URL (called from Electron with env config)
   */
  setBaseUrl(url: string) {
    this.baseUrl = url
    this.client.defaults.baseURL = `${url}/api/v1`
  }

  // ==================== Health ====================

  async checkHealth(): Promise<{ status: string }> {
    const response = await axios.get(`${this.baseUrl}/health`)
    return response.data
  }

  // ==================== Workflows ====================

  async getWorkflows(): Promise<Workflow[]> {
    const response = await this.client.get('/workflows')
    return response.data.workflows || response.data || []
  }

  async getWorkflow(id: string): Promise<Workflow> {
    const response = await this.client.get(`/workflows/${id}`)
    return response.data
  }

  async createWorkflow(data: WorkflowCreateRequest): Promise<Workflow> {
    const response = await this.client.post('/workflows', data)
    return response.data
  }

  async startWorkflow(id: string): Promise<ApiResponse<Workflow>> {
    const response = await this.client.post(`/workflows/${id}/run`)
    return response.data
  }

  async cancelWorkflow(id: string): Promise<ApiResponse<Workflow>> {
    const response = await this.client.post(`/workflows/${id}/cancel`)
    return response.data
  }

  async deleteWorkflow(id: string): Promise<void> {
    await this.client.delete(`/workflows/${id}`)
  }

  // ==================== Tasks ====================

  async getTasks(workflowId?: string): Promise<Task[]> {
    const url = workflowId ? `/workflows/${workflowId}/tasks` : '/tasks'
    const response = await this.client.get(url)
    return response.data.tasks || response.data
  }

  async getTask(id: string): Promise<Task> {
    const response = await this.client.get(`/tasks/${id}`)
    return response.data
  }

  async retryTask(id: string): Promise<Task> {
    const response = await this.client.post(`/tasks/${id}/retry`)
    return response.data
  }

  // ==================== Workers ====================

  async getWorkers(): Promise<Worker[]> {
    const response = await this.client.get('/workers')
    return response.data.workers || response.data
  }

  async getWorker(id: string): Promise<Worker> {
    const response = await this.client.get(`/workers/${id}`)
    return response.data
  }

  // ==================== Queue ====================

  async getQueueStats(): Promise<QueueStats> {
    const response = await this.client.get('/queue/stats')
    return response.data
  }

  // ==================== Metrics ====================

  async getMetrics(): Promise<string> {
    const response = await axios.get(`${this.baseUrl}/metrics`)
    return response.data
  }

  // ==================== Chat ====================

  async sendChatMessage(message: string, conversationHistory?: Array<{role: string; content: string}>, attachments?: Array<{id: string; path: string; type: string; filename: string}>): Promise<{chat_id: string; status: string; message: string}> {
    const response = await this.client.post('/chat', {
      message,
      conversation_history: conversationHistory,
      attachments: attachments,
    })
    return response.data
  }

  async getChatStatus(chatId: string): Promise<{chat_id: string; status: string; response: string | null; downloads?: Array<{filename: string; content: string; preview: string}>; tasks_completed: number; tasks_total: number}> {
    const response = await this.client.get(`/chat/${chatId}`)
    return response.data
  }

  getChatStreamUrl(chatId: string): string {
    // SSE EventSource needs full URL, not relative path
    // In Electron, window.location.origin may not work, so always use explicit backend URL
    // The Vite proxy doesn't work well with EventSource, so we connect directly to backend
    const backendUrl = this.baseUrl && this.baseUrl.trim().length > 0
      ? this.baseUrl
      : 'http://localhost:8000'
    return `${backendUrl}/api/v1/chat/${chatId}/stream`
  }

  async listChats(limit: number = 20): Promise<{chats: Array<{chat_id: string; title: string; status: string; created_at: string; intent: string; message_preview: string}>}> {
    const response = await this.client.get(`/chat?limit=${limit}`)
    return response.data
  }

  // ==================== Chat Sessions ====================

  async saveChatSession(session: {
    session_id?: string;
    title: string;
    messages: Array<{id: string; role: string; content: string; timestamp: string; downloads?: Array<{filename: string; content: string; preview: string}>}>;
  }): Promise<{id: string; title: string; messages: Array<unknown>; message_count: number; created_at: string; updated_at: string}> {
    const response = await this.client.post('/chat/sessions', session)
    return response.data
  }

  async listChatSessions(limit: number = 50): Promise<{sessions: Array<{id: string; title: string; messages: Array<unknown>; message_count: number; last_message_preview: string; created_at: string; updated_at: string}>}> {
    const response = await this.client.get(`/chat/sessions?limit=${limit}`)
    return response.data
  }

  async getChatSession(sessionId: string): Promise<{id: string; title: string; messages: Array<unknown>; message_count: number; created_at: string; updated_at: string}> {
    const response = await this.client.get(`/chat/sessions/${sessionId}`)
    return response.data
  }

  async deleteChatSession(sessionId: string): Promise<{status: string; session_id: string}> {
    const response = await this.client.delete(`/chat/sessions/${sessionId}`)
    return response.data
  }

  // ==================== Feedback ====================

  async submitFeedback(feedback: {
    message_id: string;
    feedback_type: 'thumbs_up' | 'thumbs_down';
    session_id?: string;
    comment?: string;
    user_message?: string;
    assistant_response?: string;
    tools_used?: string[];
  }): Promise<{status: string; feedback_id: string; feedback_type: string}> {
    const response = await this.client.post('/chat/feedback', feedback)
    return response.data
  }

  async getFeedbackStats(): Promise<{thumbs_up: number; thumbs_down: number; total: number; satisfaction_rate: number | null}> {
    const response = await this.client.get('/chat/feedback/stats')
    return response.data
  }

  // ==================== System Status ====================

  async getOfflineStatus(): Promise<{
    offline_mode: boolean
    auto_detected: boolean
    force_offline: boolean
    last_network_check: string
    features: Record<string, { available: boolean; note: string }>
  }> {
    // Health endpoints are at root, not under /api/v1
    // In dev mode (baseUrl=''), relative URL works with Vite proxy
    // In prod mode, we need full URL
    const url = this.baseUrl ? `${this.baseUrl}/health/offline` : '/health/offline'
    const response = await axios.get(url)
    return response.data
  }

  async getModelsStatus(): Promise<{
    multi_model_enabled: boolean
    default_model: string
    configured_models: Record<string, string>
    role_assignments: Record<string, string>
    provider?: string
    model_names?: Record<string, string>
    role_slots?: Record<string, string>
  }> {
    // Health endpoints are at root, not under /api/v1
    const url = this.baseUrl ? `${this.baseUrl}/health/models` : '/health/models'
    const response = await axios.get(url)
    return response.data
  }

  // ==================== Memory ====================

  async searchMemories(params?: {
    query?: string
    memory_type?: string
    user_id?: string
    topic?: string
    limit?: number
  }): Promise<{ memories: Array<{
    id: string
    content: string
    memory_type: string
    user_id: string
    topic?: string
    importance: number
    created_at: string
    last_accessed?: string
    access_count: number
  }> }> {
    const searchParams = new URLSearchParams()
    if (params?.query) searchParams.set('query', params.query)
    if (params?.memory_type) searchParams.set('memory_type', params.memory_type)
    if (params?.user_id) searchParams.set('user_id', params.user_id)
    if (params?.topic) searchParams.set('topic', params.topic)
    if (params?.limit) searchParams.set('limit', params.limit.toString())
    
    const response = await this.client.get(`/memory/search?${searchParams}`)
    return response.data
  }

  async getMemoryStats(): Promise<{
    total: number
    by_type: Record<string, number>
    by_user: Record<string, number>
  }> {
    const response = await this.client.get('/memory/stats')
    return response.data
  }

  async deleteMemory(memoryId: string): Promise<{ success: boolean }> {
    const response = await this.client.delete(`/memory/${memoryId}`)
    return response.data
  }

  // ==================== Checkpoints ====================

  async createCheckpoint(workflowId: string, reason?: string, description?: string): Promise<{
    success: boolean
    checkpoint: {
      id: string
      workflow_id: string
      reason: string
      description?: string
      workflow_status: string
      last_completed_step?: number
      created_at: string
    }
  }> {
    const response = await this.client.post('/checkpoints', {
      workflow_id: workflowId,
      reason: reason || 'manual',
      description,
    })
    return response.data
  }

  async getWorkflowCheckpoints(workflowId: string, limit: number = 10): Promise<{
    workflow_id: string
    checkpoints: Array<{
      id: string
      workflow_id: string
      reason: string
      description?: string
      workflow_status: string
      last_completed_step?: number
      created_at: string
    }>
    count: number
  }> {
    const response = await this.client.get(`/checkpoints/workflow/${workflowId}?limit=${limit}`)
    return response.data
  }

  async restoreCheckpoint(checkpointId: string, resetFailedTasks: boolean = true): Promise<{
    success: boolean
    workflow_id: string
    checkpoint_id: string
    tasks_reset: number
    message: string
  }> {
    const response = await this.client.post(`/checkpoints/${checkpointId}/restore`, {
      reset_failed_tasks: resetFailedTasks,
    })
    return response.data
  }

  async deleteCheckpoint(checkpointId: string): Promise<{ success: boolean }> {
    const response = await this.client.delete(`/checkpoints/${checkpointId}`)
    return response.data
  }

  // ==================== Admin API ====================

  /**
   * Repair stuck tasks and workflows
   */
  async adminRepair(dryRun: boolean = false): Promise<RepairResult> {
    const response = await this.client.post('/admin/repair', { dry_run: dryRun })
    return response.data
  }

  /**
   * Clear completed workflows older than specified days
   */
  async adminClearCompleted(olderThanDays: number = 7): Promise<ClearResult> {
    const response = await this.client.post('/admin/clear-completed', { older_than_days: olderThanDays })
    return response.data
  }

  /**
   * DANGER: Clear all workflows and tasks
   */
  async adminClearAll(confirmPhrase: string): Promise<ClearResult> {
    const response = await this.client.post('/admin/clear-all', { confirm: confirmPhrase })
    return response.data
  }

  /**
   * Get system statistics
   */
  async adminGetStats(): Promise<SystemStats> {
    const response = await this.client.get('/admin/stats')
    return response.data
  }

  /**
   * Clean up dead workers
   */
  async adminCleanupDeadWorkers(timeoutSeconds: number = 60): Promise<DeadWorkerCleanupResult> {
    const response = await this.client.post('/admin/workers/cleanup-dead', { timeout_seconds: timeoutSeconds })
    return response.data
  }

  /**
   * Get detailed queue stats
   */
  async adminGetQueueStats(): Promise<{ streams: Record<string, { length: number; groups: number; pending: number }>; total_messages: number }> {
    const response = await this.client.get('/admin/queue/stats')
    return response.data
  }

  /**
   * Clear a specific capability queue
   */
  async adminClearQueue(capability: string): Promise<QueueClearResult> {
    const response = await this.client.post(`/admin/queue/clear/${capability}`)
    return response.data
  }

  // ==================== RAG API ====================

  /**
   * Get RAG health status
   */
  async getRagHealth(): Promise<{
    status: string
    qdrant_connected: boolean
    embedding_model: string
    collections: string[]
    document_count: number
  }> {
    const response = await this.client.get('/rag/health')
    return response.data
  }

  /**
   * Upload document to RAG
   */
  async uploadDocument(content: string, filename: string, metadata?: Record<string, unknown>): Promise<{
    status: string
    document_id: string
    chunks_created: number
    filename: string
  }> {
    const response = await this.client.post('/rag/upload', {
      content,
      filename,
      metadata,
    })
    return response.data
  }

  /**
   * Search documents in RAG
   */
  async searchDocuments(query: string, topK: number = 5): Promise<{
    query: string
    results: Array<{
      content: string
      score: number
      metadata: Record<string, unknown>
    }>
    total_results: number
  }> {
    const response = await this.client.post('/rag/search', { query, top_k: topK })
    return response.data
  }

  /**
   * List all documents
   */
  async listDocuments(): Promise<{
    documents: Array<{
      id: string
      filename: string
      chunk_count: number
      created_at: string
    }>
    total: number
  }> {
    const response = await this.client.get('/rag/documents')
    return response.data
  }

  /**
   * Delete a document
   */
  async deleteDocument(documentId: string): Promise<{ status: string; document_id: string }> {
    const response = await this.client.delete(`/rag/documents/${documentId}`)
    return response.data
  }

  // ==================== Voice API ====================

  /**
   * Transcribe audio to text (base64 input)
   */
  async transcribeAudio(audioBase64: string, language?: string, format: string = 'wav'): Promise<{
    text: string
    language: string
    duration: number
    segments: Array<{ start: number; end: number; text: string }>
    audio_id?: string
  }> {
    // Voice routes are at /api/v1/voice
    const response = await this.client.post('/voice/transcribe', {
      audio_base64: audioBase64,
      language,
      format,
    })
    return response.data
  }

  /**
   * Transcribe audio file directly
   */
  async transcribeAudioFile(file: File, language?: string): Promise<{
    text: string
    language: string
    duration: number
    filename: string
    segments: Array<{ start: number; end: number; text: string }>
  }> {
    const formData = new FormData()
    formData.append('file', file)
    if (language) {
      formData.append('language', language)
    }
    
    const response = await this.client.post('/voice/transcribe/file', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    })
    return response.data
  }

  /**
   * Synthesize text to speech
   */
  async synthesizeSpeech(text: string, voice?: string, format: string = 'wav', save: boolean = false): Promise<{
    audio_base64: string
    format: string
    size: number
    text: string
    voice: string
    audio_id?: string
  }> {
    const response = await this.client.post('/voice/synthesize', {
      text,
      voice,
      format,
      save,
    })
    return response.data
  }

  /**
   * Get speech synthesis stream URL
   */
  getSpeechStreamUrl(text: string, voice?: string, format: string = 'wav'): string {
    const params = new URLSearchParams({ text, format })
    if (voice) params.set('voice', voice)
    const backendUrl = this.baseUrl || 'http://localhost:8000'
    return `${backendUrl}/api/v1/voice/synthesize/stream?${params}`
  }

  /**
   * Upload audio recording
   */
  async uploadAudio(file: File): Promise<{
    id: string
    filename: string
    path: string
    size: number
    content_type: string
    duration: number
    created_at: string
    already_exists?: boolean
  }> {
    const formData = new FormData()
    formData.append('file', file)
    
    const response = await this.client.post('/voice/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    })
    return response.data
  }

  /**
   * List audio recordings
   */
  async listRecordings(limit: number = 50, offset: number = 0): Promise<{
    recordings: Array<{
      id: string
      filename: string
      path: string
      size: number
      content_type: string
      duration: number
      transcription?: string
      language?: string
      is_synthesized: boolean
      created_at: string
    }>
    count: number
    limit: number
    offset: number
  }> {
    const response = await this.client.get(`/voice/recordings?limit=${limit}&offset=${offset}`)
    return response.data
  }

  /**
   * Get recording audio URL
   */
  getRecordingAudioUrl(audioId: string): string {
    const backendUrl = this.baseUrl || 'http://localhost:8000'
    return `${backendUrl}/api/v1/voice/recordings/${audioId}/audio`
  }

  /**
   * Delete audio recording
   */
  async deleteRecording(audioId: string): Promise<{ status: string; id: string }> {
    const response = await this.client.delete(`/voice/recordings/${audioId}`)
    return response.data
  }

  /**
   * Get available TTS voices
   */
  async getAvailableVoices(): Promise<{
    voices: Array<{
      engine: string
      id: string
      name: string
      language: string
      description: string
    }>
    piper_available: boolean
    espeak_available: boolean
  }> {
    const response = await this.client.get('/voice/voices')
    return response.data
  }

  /**
   * Get available Whisper models info
   */
  async getWhisperModels(): Promise<{
    models: Array<{
      id: string
      name: string
      size: string
      vram: string
      speed: string
      description: string
    }>
    current_model: string
  }> {
    const response = await this.client.get('/voice/models')
    return response.data
  }

  // ==================== Multi-Model Discussions ====================

  /**
   * Get available models for discussions
   */
  async getDiscussionModels(): Promise<{
    models: Array<{ model: string; name: string; slot: string }>
    multi_model_enabled: boolean
  }> {
    const response = await this.client.get('/discussions/models')
    return response.data
  }

  /**
   * List past discussions from database
   */
  async getDiscussionHistory(limit: number = 50, status?: string): Promise<{
    discussions: Array<{
      id: string
      query: string
      mode: string
      status: string
      participating_models: Array<{ model: string; name: string; role: string }>
      final_answer?: string
      created_at: string
      completed_at?: string
    }>
    total: number
  }> {
    const params = new URLSearchParams()
    params.append('limit', limit.toString())
    if (status) params.append('status', status)
    const response = await this.client.get(`/discussions/history?${params.toString()}`)
    return response.data
  }

  /**
   * Get a past discussion by ID (works for both active and completed)
   */
  async getPastDiscussion(discussionId: string): Promise<{
    id: string
    query: string
    mode: string
    status: string
    participating_models: Array<{ model: string; name: string; role: string }>
    turns: Array<{
      turn_number: number
      responses: Array<{
        model_id: string
        model_name: string
        role: string
        content: string
        confidence: number
        timestamp: string
      }>
      summary?: string
      consensus_reached: boolean
    }>
    final_answer?: string
    created_at: string
    completed_at?: string
  }> {
    const response = await this.client.get(`/discussions/history/${discussionId}`)
    return response.data
  }

  /**
   * Start a new multi-model discussion
   */
  async createDiscussion(params: {
    query: string
    mode?: 'debate' | 'consensus' | 'review' | 'round_robin' | 'expert_panel'
    model_ids?: string[]
    max_turns?: number
    conversation_history?: Array<{ role: string; content: string }>
  }): Promise<{
    discussion_id: string
    status: string
    mode: string
    participating_models: Array<{ model: string; name: string; role: string }>
    message: string
  }> {
    const response = await this.client.post('/discussions', params)
    return response.data
  }

  /**
   * Get discussion state
   */
  async getDiscussion(discussionId: string): Promise<{
    discussion_id: string
    query: string
    mode: string
    participating_models: Array<{ model: string; name: string; role: string }>
    turns: Array<{
      turn_number: number
      responses: Array<{
        model_id: string
        model_name: string
        role: string
        content: string
        confidence: number
        timestamp: string
      }>
      summary?: string
      consensus_reached: boolean
    }>
    final_answer?: string
    phase: string
    started_at: string
    completed_at?: string
  }> {
    const response = await this.client.get(`/discussions/${discussionId}`)
    return response.data
  }

  /**
   * Get discussion stream URL for SSE
   */
  getDiscussionStreamUrl(discussionId: string): string {
    const backendUrl = this.baseUrl || 'http://localhost:8000'
    return `${backendUrl}/api/v1/discussions/${discussionId}/stream`
  }

  /**
   * Get WebSocket URL for discussion
   */
  getDiscussionWebSocketUrl(discussionId: string): string {
    const backendUrl = this.baseUrl || 'http://localhost:8000'
    const wsUrl = backendUrl.replace('http://', 'ws://').replace('https://', 'wss://')
    return `${wsUrl}/api/v1/discussions/${discussionId}/ws`
  }

  /**
   * Stop a discussion immediately
   */
  async stopDiscussion(discussionId: string): Promise<{
    discussion_id: string
    status: string
    message: string
  }> {
    const response = await this.client.post(`/discussions/${discussionId}/stop`)
    return response.data
  }

  /**
   * Start a discussion and wait for completion (synchronous)
   */
  async discussAndWait(params: {
    query: string
    mode?: 'debate' | 'consensus' | 'review' | 'round_robin' | 'expert_panel'
    model_ids?: string[]
    max_turns?: number
    conversation_history?: Array<{ role: string; content: string }>
  }): Promise<{
    chat_id: string
    response: string
    discussion_mode: string
    models_used: string[]
    turns: number
    metadata: Record<string, unknown>
  }> {
    const response = await this.client.post('/discussions/chat-discuss', params)
    return response.data
  }

  // ==================== Generic Methods ====================

  async post<T>(url: string, data?: unknown): Promise<{ data: T }> {
    const response = await this.client.post(url, data)
    return response
  }

  async get<T>(url: string): Promise<{ data: T }> {
    const response = await this.client.get(url)
    return response
  }

  getBaseUrl(): string {
    return this.baseUrl
  }
}

// Singleton instance
export const api = new HelixAPIClient()

// Initialize with Electron config if available
if (typeof window !== 'undefined' && window.electronAPI) {
  window.electronAPI.getOrchestratorUrl().then((url) => {
    api.setBaseUrl(url)
  })
}

export default api
