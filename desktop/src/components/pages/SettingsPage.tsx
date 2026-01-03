/**
 * HelixAI Settings Page
 * 
 * Comprehensive settings and admin panel for system management.
 */

import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api'
import { useAppStore } from '@/stores'
import type { Worker } from '@/types'

// Tab type
type SettingsTab = 'general' | 'workers' | 'rag' | 'memory' | 'admin'

export function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>('general')
  const { settings, updateSettings, darkMode, setDarkMode } = useAppStore()

  const tabs: { id: SettingsTab; label: string; icon: string }[] = [
    { id: 'general', label: 'General', icon: '⚙️' },
    { id: 'workers', label: 'Workers', icon: '🔧' },
    { id: 'rag', label: 'Documents', icon: '📚' },
    { id: 'memory', label: 'Memory', icon: '🧠' },
    { id: 'admin', label: 'Admin', icon: '🛡️' },
  ]

  return (
    <div className="h-full flex bg-gray-50 dark:bg-gray-900">
      {/* Settings Sidebar */}
      <div className="w-48 border-r border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
        <div className="p-4">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-white">Settings</h2>
        </div>
        <nav className="space-y-1 px-2">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${
                activeTab === tab.id
                  ? 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300'
                  : 'text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700'
              }`}
            >
              <span>{tab.icon}</span>
              <span>{tab.label}</span>
            </button>
          ))}
        </nav>
      </div>

      {/* Settings Content */}
      <div className="flex-1 overflow-auto p-6">
        {activeTab === 'general' && (
          <GeneralSettings settings={settings} updateSettings={updateSettings} darkMode={darkMode} setDarkMode={setDarkMode} />
        )}
        {activeTab === 'workers' && <WorkersPanel />}
        {activeTab === 'rag' && <RAGPanel />}
        {activeTab === 'memory' && <MemoryPanel />}
        {activeTab === 'admin' && <AdminPanel />}
      </div>
    </div>
  )
}

// ==================== General Settings ====================

interface AppSettingsType {
  orchestratorUrl: string
  theme: 'light' | 'dark' | 'system'
  notifications: boolean
  autoRefresh: boolean
  refreshInterval: number
}

interface GeneralSettingsProps {
  settings: AppSettingsType
  updateSettings: (settings: Partial<AppSettingsType>) => void
  darkMode: boolean
  setDarkMode: (dark: boolean) => void
}

function GeneralSettings({ settings, updateSettings, darkMode, setDarkMode }: GeneralSettingsProps) {
  // Keep API client pointed at the configured orchestrator URL
  useEffect(() => {
    if (settings.orchestratorUrl) {
      api.setBaseUrl(settings.orchestratorUrl)
    }
  }, [settings.orchestratorUrl])

  const { data: health, isLoading: healthLoading, isFetching: healthFetching, error: healthError, refetch: refetchHealth } = useQuery({
    queryKey: ['health'],
    queryFn: api.checkHealth.bind(api),
    refetchInterval: 10000,
    retry: 2,
  })

  const { data: modelsStatus } = useQuery({
    queryKey: ['modelsStatus'],
    queryFn: api.getModelsStatus.bind(api),
  })

  return (
    <div className="max-w-2xl space-y-6">
      <h3 className="text-xl font-semibold text-gray-800 dark:text-white">General Settings</h3>

      {/* Connection Status */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">Connection</h4>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-gray-400">Orchestrator URL</span>
            <span className="text-sm font-mono text-gray-800 dark:text-gray-200">{settings.orchestratorUrl}</span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="text-sm text-gray-600 dark:text-gray-400">Status</span>
              <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                healthLoading || healthFetching
                  ? 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400'
                  : health?.status === 'ok' || health?.status === 'healthy'
                    ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300'
                    : 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-300'
              }`}>
                {healthLoading || healthFetching ? 'Checking...' : (health?.status === 'ok' || health?.status === 'healthy') ? 'Connected' : 'Disconnected'}
              </span>
            </div>
            <button
              onClick={() => refetchHealth()}
              className="px-2 py-1 text-xs rounded border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700"
            >
              Retry
            </button>
          </div>
          {healthError && (
            <p className="text-xs text-red-500 dark:text-red-400">{(healthError as Error).message || 'Connection failed'}</p>
          )}
        </div>
      </div>

      {/* Model Configuration */}
      {modelsStatus && (() => {
        const modelNames = (modelsStatus as any).model_names as Record<string, string> | undefined
        const roleSlots = (modelsStatus as any).role_slots as Record<string, string> | undefined
        const configuredModels = modelsStatus.configured_models || {}
        const orderedSlots = ['1', '2', '3', '4', '5']
          .filter((k) => configuredModels[k])
          .map((k) => ({ slot: k, model: configuredModels[k] }))

        const modelSlots = [
          {
            label: 'Primary',
            value: modelsStatus.default_model || '—',
            name: modelNames?.default,
          },
          ...orderedSlots.map(({ slot, model }) => ({
            label: `Slot ${slot}`,
            value: model,
            name: modelNames?.[slot],
          })),
        ]

        const uniqueModels = new Set([modelsStatus.default_model, ...orderedSlots.map((s) => s.model)].filter(Boolean))
        const multiModelEffective = modelsStatus.multi_model_enabled || uniqueModels.size > 1

        return (
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
            <h4 className="font-medium text-gray-800 dark:text-white mb-4">Models</h4>
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-600 dark:text-gray-400">Multi-Model</span>
                <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                  multiModelEffective
                    ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300'
                    : 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400'
                }`}>
                  {multiModelEffective ? 'Enabled' : 'Disabled'}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {modelSlots.map((m) => (
                  <div key={`${m.label}-${m.value}`} className="px-3 py-2 rounded-lg bg-gray-50 dark:bg-gray-700/50 border border-gray-200 dark:border-gray-600">
                    <p className="text-xs text-gray-500 dark:text-gray-400">{m.label}</p>
                    <p className="text-sm font-mono text-gray-800 dark:text-gray-100 truncate">{m.value}</p>
                    {m.name && m.name !== m.value && (
                      <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">{m.name}</p>
                    )}
                  </div>
                ))}
              </div>
              {Object.keys(modelsStatus.role_assignments || {}).length > 0 && (
                <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                  <p className="text-xs font-medium text-gray-700 dark:text-gray-300 mb-2">Role routing</p>
                  <div className="space-y-1">
                    {Object.entries(modelsStatus.role_assignments || {}).map(([role, model]) => (
                      <div key={role} className="flex items-center justify-between gap-3">
                        <span className="text-sm text-gray-600 dark:text-gray-400 capitalize">{role}</span>
                        <div className="flex items-center gap-2 min-w-0">
                          {roleSlots?.[role] && (
                            <span className="text-[11px] px-2 py-0.5 rounded bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300">
                              {roleSlots[role] === 'default' ? 'Primary' : `Slot ${roleSlots[role]}`}
                            </span>
                          )}
                          <span className="text-sm font-mono text-gray-800 dark:text-gray-200 truncate">{model}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {multiModelEffective && !modelsStatus.multi_model_enabled && (
                <p className="text-xs text-amber-600 dark:text-amber-300">
                  Multi-model slots detected from environment; backend flag not set but multiple models are configured.
                </p>
              )}
            </div>
          </div>
        )
      })()}

      {/* Appearance */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">Appearance</h4>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-gray-400">Dark Mode</span>
            <button
              onClick={() => setDarkMode(!darkMode)}
              className={`relative w-11 h-6 rounded-full transition-colors ${
                darkMode ? 'bg-blue-600' : 'bg-gray-300 dark:bg-gray-600'
              }`}
            >
              <span
                className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                  darkMode ? 'translate-x-5' : ''
                }`}
              />
            </button>
          </div>
        </div>
      </div>

      {/* Behavior */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">Behavior</h4>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-gray-400">Notifications</span>
            <button
              onClick={() => updateSettings({ notifications: !settings.notifications })}
              className={`relative w-11 h-6 rounded-full transition-colors ${
                settings.notifications ? 'bg-blue-600' : 'bg-gray-300 dark:bg-gray-600'
              }`}
            >
              <span
                className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                  settings.notifications ? 'translate-x-5' : ''
                }`}
              />
            </button>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-gray-400">Auto-refresh</span>
            <button
              onClick={() => updateSettings({ autoRefresh: !settings.autoRefresh })}
              className={`relative w-11 h-6 rounded-full transition-colors ${
                settings.autoRefresh ? 'bg-blue-600' : 'bg-gray-300 dark:bg-gray-600'
              }`}
            >
              <span
                className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                  settings.autoRefresh ? 'translate-x-5' : ''
                }`}
              />
            </button>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-gray-400">Refresh Interval</span>
            <select
              value={settings.refreshInterval}
              onChange={(e) => updateSettings({ refreshInterval: Number(e.target.value) })}
              className="px-2 py-1 border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 text-sm text-gray-800 dark:text-gray-200"
            >
              <option value={1000}>1 second</option>
              <option value={2000}>2 seconds</option>
              <option value={5000}>5 seconds</option>
              <option value={10000}>10 seconds</option>
              <option value={30000}>30 seconds</option>
            </select>
          </div>
        </div>
      </div>

      {/* Data Persistence */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">💾 Data Persistence</h4>
        <div className="space-y-3">
          <div className="text-sm text-gray-600 dark:text-gray-400">
            <p className="mb-2">Uploaded files (images, audio) are stored in a configurable directory:</p>
            <div className="bg-gray-50 dark:bg-gray-900 p-3 rounded font-mono text-xs">
              <p className="text-gray-800 dark:text-gray-200">
                <span className="text-gray-500 dark:text-gray-400">Default:</span> ~/.helixai/data
              </p>
              <p className="text-gray-600 dark:text-gray-400 mt-1">
                <span className="text-gray-500 dark:text-gray-400">Override:</span> Set HELIXAI_DATA_DIR env variable
              </p>
            </div>
          </div>
          <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
            <p className="text-xs text-gray-500 dark:text-gray-400 mb-2">Subdirectories:</p>
            <ul className="space-y-1 text-sm text-gray-600 dark:text-gray-400">
              <li className="flex items-center gap-2">
                <span className="text-blue-600 dark:text-blue-400">📁</span>
                <code className="text-xs bg-gray-100 dark:bg-gray-700 px-2 py-0.5 rounded">images/</code>
                <span className="text-xs">Vision analysis uploads</span>
              </li>
              <li className="flex items-center gap-2">
                <span className="text-purple-600 dark:text-purple-400">📁</span>
                <code className="text-xs bg-gray-100 dark:bg-gray-700 px-2 py-0.5 rounded">audio/</code>
                <span className="text-xs">Voice recordings (STT/TTS)</span>
              </li>
            </ul>
          </div>
          <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
            <p className="text-xs text-green-600 dark:text-green-400">
              ✅ Data persists across system reboots (no longer stored in /tmp)
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}

// ==================== Workers Panel ====================

function WorkersPanel() {
  const queryClient = useQueryClient()

  const { data: workers, isLoading } = useQuery({
    queryKey: ['workers'],
    queryFn: api.getWorkers.bind(api),
    refetchInterval: 5000,
  })

  const cleanupMutation = useMutation({
    mutationFn: (timeoutSeconds: number) => api.adminCleanupDeadWorkers(timeoutSeconds),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['workers'] })
    },
  })

  const getStatusColor = (status: Worker['status']) => {
    switch (status) {
      case 'IDLE':
        return 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300'
      case 'BUSY':
        return 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-300'
      case 'OFFLINE':
        return 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-300'
      default:
        return 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400'
    }
  }

  const formatLastHeartbeat = (timestamp: string) => {
    const diff = Date.now() - new Date(timestamp).getTime()
    const seconds = Math.floor(diff / 1000)
    if (seconds < 60) return `${seconds}s ago`
    const minutes = Math.floor(seconds / 60)
    if (minutes < 60) return `${minutes}m ago`
    return 'long ago'
  }

  return (
    <div className="max-w-4xl space-y-6">
      <div className="flex items-center justify-between">
        <h3 className="text-xl font-semibold text-gray-800 dark:text-white">Workers</h3>
        <button
          onClick={() => cleanupMutation.mutate(60)}
          disabled={cleanupMutation.isPending}
          className="px-3 py-1.5 bg-red-600 hover:bg-red-700 text-white text-sm rounded-lg disabled:opacity-50"
        >
          {cleanupMutation.isPending ? 'Cleaning...' : 'Cleanup Dead Workers'}
        </button>
      </div>

      {cleanupMutation.isSuccess && (
        <div className="p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg text-sm text-green-700 dark:text-green-300">
          Removed {cleanupMutation.data.removed_count} dead workers
        </div>
      )}

      {isLoading ? (
        <div className="text-gray-500 dark:text-gray-400">Loading workers...</div>
      ) : !workers?.length ? (
        <div className="bg-white dark:bg-gray-800 rounded-lg p-8 border border-gray-200 dark:border-gray-700 text-center">
          <p className="text-gray-500 dark:text-gray-400">No workers registered</p>
          <p className="text-sm text-gray-400 dark:text-gray-500 mt-2">
            Start workers with: <code className="font-mono">python -m workers.llm_worker.llm_worker</code>
          </p>
        </div>
      ) : (
        <div className="grid gap-4">
          {workers.map((worker) => (
            <div
              key={worker.worker_id}
              className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-gray-800 dark:text-white">{worker.worker_type}</span>
                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${getStatusColor(worker.status)}`}>
                      {worker.status}
                    </span>
                  </div>
                  <p className="text-xs text-gray-500 dark:text-gray-400 font-mono mt-1">{worker.worker_id}</p>
                </div>
                <div className="text-right text-sm">
                  <p className="text-gray-600 dark:text-gray-400">
                    Last heartbeat: {formatLastHeartbeat(worker.last_heartbeat)}
                  </p>
                  <p className="text-gray-500 dark:text-gray-500 text-xs mt-1">
                    Tasks: {worker.total_tasks_completed} completed, {worker.total_tasks_failed} failed
                  </p>
                </div>
              </div>
              <div className="mt-3 flex flex-wrap gap-1">
                {worker.capabilities?.task_types?.map((cap) => (
                  <span
                    key={cap}
                    className="px-2 py-0.5 bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400 text-xs rounded"
                  >
                    {cap}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ==================== RAG Panel ====================

function RAGPanel() {
  const [uploadContent, setUploadContent] = useState('')
  const [uploadFilename, setUploadFilename] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [uploadError, setUploadError] = useState<string | null>(null)

  const { data: ragHealth, isLoading: healthLoading } = useQuery({
    queryKey: ['ragHealth'],
    queryFn: api.getRagHealth.bind(api),
    retry: false,
  })

  const { data: documents, isLoading: docsLoading, refetch: refetchDocs } = useQuery({
    queryKey: ['ragDocuments'],
    queryFn: api.listDocuments.bind(api),
    retry: false,
  })

  const { data: searchResults, refetch: doSearch, isFetching: searching } = useQuery({
    queryKey: ['ragSearch', searchQuery],
    queryFn: () => api.searchDocuments(searchQuery),
    enabled: false,
  })

  const uploadMutation = useMutation({
    mutationFn: () => api.uploadDocument(uploadContent, uploadFilename),
    onSuccess: () => {
      setUploadContent('')
      setUploadFilename('')
      setUploadError(null)
      refetchDocs()
    },
    onError: (err: Error) => {
      setUploadError(err.message || 'Upload failed')
    },
  })

  const fileUploadMutation = useMutation({
    mutationFn: async (file: File) => {
      const formData = new FormData()
      formData.append('files', file)
      const response = await fetch('http://localhost:8000/api/v1/rag/upload/files', {
        method: 'POST',
        body: formData,
      })
      if (!response.ok) {
        const err = await response.json().catch(() => ({ detail: 'Upload failed' }))
        throw new Error(err.detail || 'Upload failed')
      }
      return response.json()
    },
    onSuccess: () => {
      setUploadError(null)
      refetchDocs()
    },
    onError: (err: Error) => {
      setUploadError(err.message || 'File upload failed')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (docId: string) => api.deleteDocument(docId),
    onSuccess: () => {
      refetchDocs()
    },
  })

  const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      fileUploadMutation.mutate(file)
    }
    e.target.value = '' // Reset input
  }

  return (
    <div className="max-w-4xl space-y-6">
      <h3 className="text-xl font-semibold text-gray-800 dark:text-white">Document Store (RAG)</h3>

      {/* RAG Status */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-3">Status</h4>
        {healthLoading ? (
          <p className="text-gray-500">Checking RAG status...</p>
        ) : ragHealth?.qdrant_connected ? (
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 bg-green-500 rounded-full" />
              <span className="text-sm text-green-600 dark:text-green-400">Qdrant connected</span>
            </div>
            <p className="text-sm text-gray-600 dark:text-gray-400">
              Model: {ragHealth.embedding_model} | Documents: {ragHealth.document_count}
            </p>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 bg-red-500 rounded-full" />
            <span className="text-sm text-red-600 dark:text-red-400">Qdrant not connected</span>
          </div>
        )}
      </div>

      {/* Upload Document */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-3">Upload Document</h4>
        <div className="space-y-4">
          {/* File Upload */}
          <div>
            <label className="block text-sm text-gray-600 dark:text-gray-400 mb-2">
              Upload File (PDF, DOCX, TXT, or any text file)
            </label>
            <div className="flex gap-2">
              <input
                type="file"
                onChange={handleFileSelect}
                accept=".pdf,.docx,.txt,.md,.json,.csv,.py,.js,.ts,.html,.xml"
                className="flex-1 text-sm text-gray-600 dark:text-gray-400
                  file:mr-4 file:py-2 file:px-4
                  file:rounded-lg file:border-0
                  file:text-sm file:font-medium
                  file:bg-blue-50 file:text-blue-700
                  hover:file:bg-blue-100
                  dark:file:bg-blue-900 dark:file:text-blue-300"
              />
              {fileUploadMutation.isPending && (
                <span className="text-sm text-gray-500">Uploading...</span>
              )}
            </div>
          </div>

          {/* Text Paste */}
          <div className="border-t border-gray-200 dark:border-gray-700 pt-4">
            <label className="block text-sm text-gray-600 dark:text-gray-400 mb-2">
              Or paste text content
            </label>
            <input
              type="text"
              placeholder="Filename (e.g., guide.md)"
              value={uploadFilename}
              onChange={(e) => setUploadFilename(e.target.value)}
              className="w-full px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200 text-sm mb-2"
            />
            <textarea
              placeholder="Paste document content here..."
              value={uploadContent}
              onChange={(e) => setUploadContent(e.target.value)}
              rows={4}
              className="w-full px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200 text-sm resize-none"
            />
            <button
              onClick={() => uploadMutation.mutate()}
              disabled={!uploadContent || !uploadFilename || uploadMutation.isPending}
              className="mt-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded-lg disabled:opacity-50"
            >
              {uploadMutation.isPending ? 'Uploading...' : 'Upload Text'}
            </button>
          </div>

          {/* Status Messages */}
          {(uploadMutation.isSuccess || fileUploadMutation.isSuccess) && (
            <p className="text-sm text-green-600 dark:text-green-400">
              ✓ Document uploaded successfully
            </p>
          )}
          {uploadError && (
            <p className="text-sm text-red-600 dark:text-red-400">{uploadError}</p>
          )}
        </div>
      </div>

      {/* Search */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
          <h4 className="font-medium text-gray-800 dark:text-white mb-3">Search Documents</h4>
          <div className="flex gap-2">
            <input
              type="text"
              placeholder="Search query..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doSearch()}
              className="flex-1 px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200 text-sm"
            />
            <button
              onClick={() => doSearch()}
              disabled={!searchQuery || searching}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded-lg disabled:opacity-50"
            >
              {searching ? 'Searching...' : 'Search'}
            </button>
          </div>
          {searchResults && (
            <div className="mt-4 space-y-2">
              {searchResults.results.length === 0 ? (
                <p className="text-sm text-gray-500">No results found</p>
              ) : (
                searchResults.results.map((result, idx) => (
                  <div key={idx} className="p-3 bg-gray-50 dark:bg-gray-900 rounded-lg">
                    <div className="flex justify-between items-start">
                      <p className="text-sm text-gray-800 dark:text-gray-200 line-clamp-3">{result.content}</p>
                      <span className="ml-2 text-xs text-gray-500">
                        Score: {(result.score * 100).toFixed(1)}%
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

      {/* Documents List */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between mb-4">
          <h4 className="font-medium text-gray-800 dark:text-white">
            Uploaded Documents ({documents?.total || 0})
          </h4>
          <button 
            onClick={() => refetchDocs()} 
            className="text-sm text-blue-600 hover:text-blue-700 dark:text-blue-400"
          >
            Refresh
          </button>
        </div>
        {docsLoading ? (
          <p className="text-gray-500">Loading documents...</p>
        ) : !documents?.documents?.length ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">No documents uploaded</p>
        ) : (
          <div className="space-y-2 max-h-96 overflow-y-auto">
            {documents.documents.map((doc: any) => (
              <DocumentItem 
                key={doc.id} 
                doc={doc} 
                onDelete={(id: string) => deleteMutation.mutate(id)} 
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// Document Item Component with Preview
function DocumentItem({ doc, onDelete }: { doc: any; onDelete: (id: string) => void }) {
  const [showPreview, setShowPreview] = useState(false)
  const [preview, setPreview] = useState<any>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)

  const loadPreview = async () => {
    if (preview) {
      setShowPreview(!showPreview)
      return
    }
    
    setLoadingPreview(true)
    try {
      const response = await fetch(`http://localhost:8000/api/v1/rag/documents/${doc.id}`)
      if (response.ok) {
        const data = await response.json()
        setPreview(data)
        setShowPreview(true)
      }
    } catch (error) {
      console.error('Failed to load preview:', error)
    } finally {
      setLoadingPreview(false)
    }
  }

  const formatBytes = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  }

  return (
    <div className="border border-gray-200 dark:border-gray-600 rounded-lg p-3 hover:bg-gray-50 dark:hover:bg-gray-700/50">
      <div className="flex items-start justify-between">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">
              {doc.filename}
            </span>
            {doc.stored_in_qdrant && (
              <span className="px-1.5 py-0.5 text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300 rounded">
                ✓ Qdrant
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 mt-1 text-xs text-gray-500 dark:text-gray-400">
            <span>{doc.chunk_count} chunks</span>
            <span>•</span>
            <span>{formatBytes(doc.size)}</span>
            <span>•</span>
            <span>{new Date(doc.uploaded_at).toLocaleDateString()}</span>
          </div>
        </div>
        <div className="flex items-center gap-2 ml-3">
          <button
            onClick={loadPreview}
            className="p-1 hover:bg-gray-200 dark:hover:bg-gray-600 rounded text-gray-600 dark:text-gray-400"
            title="Preview"
          >
            {loadingPreview ? '⏳' : showPreview ? '👁️' : '👁'}
          </button>
          <button
            onClick={() => onDelete(doc.id)}
            className="p-1 hover:bg-red-100 dark:hover:bg-red-900/30 rounded text-red-600 dark:text-red-400"
            title="Delete"
          >
            🗑️
          </button>
        </div>
      </div>

      {/* Preview Panel */}
      {showPreview && preview && (
        <div className="mt-3 pt-3 border-t border-gray-200 dark:border-gray-600 space-y-3">
          {/* Content Preview */}
          <div>
            <p className="text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">Content Preview:</p>
            <div className="bg-gray-50 dark:bg-gray-900 rounded p-2 text-xs text-gray-700 dark:text-gray-300 font-mono max-h-32 overflow-y-auto whitespace-pre-wrap">
              {preview.preview}
            </div>
          </div>

          {/* Chunks Preview */}
          {preview.chunks_preview && preview.chunks_preview.length > 0 && (
            <div>
              <p className="text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
                Chunks (showing {preview.chunks_preview.length} of {preview.chunks_count}):
              </p>
              <div className="space-y-1 max-h-48 overflow-y-auto">
                {preview.chunks_preview.map((chunk: any) => (
                  <div key={chunk.index} className="bg-gray-50 dark:bg-gray-900 rounded p-2">
                    <p className="text-xs text-gray-500 dark:text-gray-500 mb-1">Chunk {chunk.index + 1}</p>
                    <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{chunk.text}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ==================== Admin Panel ====================

function AdminPanel() {
  const queryClient = useQueryClient()
  const [clearDays, setClearDays] = useState(7)
  const [confirmClear, setConfirmClear] = useState('')

  const { data: stats, isLoading: statsLoading, refetch: refetchStats } = useQuery({
    queryKey: ['adminStats'],
    queryFn: api.adminGetStats.bind(api),
  })

  const { data: queueStats, refetch: refetchQueue } = useQuery({
    queryKey: ['adminQueueStats'],
    queryFn: api.adminGetQueueStats.bind(api),
  })

  const repairMutation = useMutation({
    mutationFn: (dryRun: boolean) => api.adminRepair(dryRun),
    onSuccess: () => {
      refetchStats()
      queryClient.invalidateQueries({ queryKey: ['workflows'] })
    },
  })

  const clearCompletedMutation = useMutation({
    mutationFn: () => api.adminClearCompleted(clearDays),
    onSuccess: () => {
      refetchStats()
      queryClient.invalidateQueries({ queryKey: ['workflows'] })
    },
  })

  const clearAllMutation = useMutation({
    mutationFn: () => api.adminClearAll(confirmClear),
    onSuccess: () => {
      setConfirmClear('')
      refetchStats()
      queryClient.invalidateQueries({ queryKey: ['workflows'] })
    },
  })

  return (
    <div className="max-w-4xl space-y-6">
      <h3 className="text-xl font-semibold text-gray-800 dark:text-white">Admin Panel</h3>

      {/* System Stats */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between mb-4">
          <h4 className="font-medium text-gray-800 dark:text-white">System Statistics</h4>
          <button onClick={() => refetchStats()} className="text-sm text-blue-600 hover:text-blue-700">
            Refresh
          </button>
        </div>
        {statsLoading ? (
          <p className="text-gray-500">Loading stats...</p>
        ) : stats ? (
          <div className="grid grid-cols-3 gap-4">
            {/* Workflows */}
            <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-3">
              <p className="text-2xl font-bold text-gray-800 dark:text-white">{stats.workflows.total}</p>
              <p className="text-sm text-gray-500">Workflows</p>
              <div className="mt-2 space-y-1">
                {Object.entries(stats.workflows.by_status).map(([status, count]) => (
                  <div key={status} className="flex justify-between text-xs">
                    <span className="text-gray-600 dark:text-gray-400">{status}</span>
                    <span className="text-gray-800 dark:text-gray-200">{count}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Tasks */}
            <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-3">
              <p className="text-2xl font-bold text-gray-800 dark:text-white">{stats.tasks.total}</p>
              <p className="text-sm text-gray-500">Tasks</p>
              <div className="mt-2 space-y-1">
                {Object.entries(stats.tasks.by_status).map(([status, count]) => (
                  <div key={status} className="flex justify-between text-xs">
                    <span className="text-gray-600 dark:text-gray-400">{status}</span>
                    <span className="text-gray-800 dark:text-gray-200">{count}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Workers */}
            <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-3">
              <p className="text-2xl font-bold text-gray-800 dark:text-white">{stats.workers.total}</p>
              <p className="text-sm text-gray-500">Workers</p>
              <div className="mt-2 space-y-1">
                {Object.entries(stats.workers.by_status).map(([status, count]) => (
                  <div key={status} className="flex justify-between text-xs">
                    <span className="text-gray-600 dark:text-gray-400">{status}</span>
                    <span className="text-gray-800 dark:text-gray-200">{count}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : null}
      </div>

      {/* Queue Stats */}
      {queueStats && (
        <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
          <div className="flex items-center justify-between mb-4">
            <h4 className="font-medium text-gray-800 dark:text-white">Queue Status</h4>
            <button onClick={() => refetchQueue()} className="text-sm text-blue-600 hover:text-blue-700">
              Refresh
            </button>
          </div>
          <div className="grid grid-cols-4 gap-3">
            {Object.entries(queueStats.streams).map(([stream, info]) => (
              <div key={stream} className="bg-gray-50 dark:bg-gray-900 rounded p-2">
                <p className="text-xs text-gray-500 truncate">{stream.replace('helixai:', '')}</p>
                <p className="text-lg font-bold text-gray-800 dark:text-white">{info.length}</p>
                <p className="text-xs text-gray-500">{info.pending} pending</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Repair Tools */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">Repair Tools</h4>
        <div className="space-y-4">
          <div>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-2">
              Repair stuck tasks and workflows (resets RUNNING→QUEUED, propagates failures)
            </p>
            <div className="flex gap-2">
              <button
                onClick={() => repairMutation.mutate(true)}
                disabled={repairMutation.isPending}
                className="px-4 py-2 bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 text-gray-800 dark:text-gray-200 text-sm rounded-lg"
              >
                Dry Run
              </button>
              <button
                onClick={() => repairMutation.mutate(false)}
                disabled={repairMutation.isPending}
                className="px-4 py-2 bg-yellow-600 hover:bg-yellow-700 text-white text-sm rounded-lg"
              >
                {repairMutation.isPending ? 'Repairing...' : 'Repair Now'}
              </button>
            </div>
            {repairMutation.isSuccess && (
              <div className="mt-2 p-2 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded text-sm text-green-700 dark:text-green-300">
                Fixed: {repairMutation.data.stuck_tasks_fixed} stuck, {repairMutation.data.orphaned_tasks_reset} orphaned,
                {repairMutation.data.failed_parents_propagated} failures propagated, {repairMutation.data.workflows_updated} workflows updated
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Cleanup Tools */}
      <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
        <h4 className="font-medium text-gray-800 dark:text-white mb-4">Cleanup</h4>
        <div className="space-y-4">
          {/* Clear Completed */}
          <div>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-2">Clear completed workflows older than:</p>
            <div className="flex gap-2 items-center">
              <select
                value={clearDays}
                onChange={(e) => setClearDays(Number(e.target.value))}
                className="px-2 py-1.5 border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-700 text-sm"
              >
                <option value={1}>1 day</option>
                <option value={7}>7 days</option>
                <option value={30}>30 days</option>
                <option value={90}>90 days</option>
              </select>
              <button
                onClick={() => clearCompletedMutation.mutate()}
                disabled={clearCompletedMutation.isPending}
                className="px-4 py-2 bg-orange-600 hover:bg-orange-700 text-white text-sm rounded-lg"
              >
                {clearCompletedMutation.isPending ? 'Clearing...' : 'Clear Completed'}
              </button>
            </div>
            {clearCompletedMutation.isSuccess && (
              <p className="mt-2 text-sm text-green-600 dark:text-green-400">
                Deleted {clearCompletedMutation.data.workflows_deleted} workflows, {clearCompletedMutation.data.tasks_deleted} tasks
              </p>
            )}
          </div>

          {/* Danger Zone */}
          <div className="pt-4 border-t border-gray-200 dark:border-gray-700">
            <h5 className="text-sm font-medium text-red-600 dark:text-red-400 mb-2">⚠️ Danger Zone</h5>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-2">
              Clear ALL workflows and tasks. Type "DELETE ALL" to confirm:
            </p>
            <div className="flex gap-2">
              <input
                type="text"
                value={confirmClear}
                onChange={(e) => setConfirmClear(e.target.value)}
                placeholder="Type DELETE ALL"
                className="px-3 py-1.5 border border-gray-200 dark:border-gray-600 rounded bg-white dark:bg-gray-900 text-sm text-gray-800 dark:text-gray-200"
              />
              <button
                onClick={() => clearAllMutation.mutate()}
                disabled={confirmClear !== 'DELETE ALL' || clearAllMutation.isPending}
                className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white text-sm rounded-lg disabled:opacity-50"
              >
                {clearAllMutation.isPending ? 'Clearing...' : 'Clear All'}
              </button>
            </div>
            {clearAllMutation.isSuccess && (
              <p className="mt-2 text-sm text-green-600 dark:text-green-400">
                Deleted {clearAllMutation.data.workflows_deleted} workflows, {clearAllMutation.data.tasks_deleted} tasks
              </p>
            )}
            {clearAllMutation.isError && (
              <p className="mt-2 text-sm text-red-600 dark:text-red-400">
                Failed to clear. Make sure confirmation is correct.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

// ==================== Memory Panel ====================

interface MemoryItem {
  id: string
  memory_type: string
  content: string
  source: string
  importance: number
  created_at: string
  last_accessed: string
  access_count: number
  metadata: Record<string, unknown>
}

function MemoryPanel() {
  const queryClient = useQueryClient()
  const [searchQuery, setSearchQuery] = useState('')
  const [filterType, setFilterType] = useState<string>('all')
  const [newMemory, setNewMemory] = useState({ content: '', type: 'fact', importance: 0.7 })
  const [showAddForm, setShowAddForm] = useState(false)

  // Fetch memory stats
  const { data: stats } = useQuery({
    queryKey: ['memoryStats'],
    queryFn: async () => {
      const res = await fetch('http://localhost:8000/api/v1/memory/stats')
      return res.json()
    },
  })

  // Fetch memories
  const { data: memoriesData, isLoading } = useQuery({
    queryKey: ['memories', searchQuery, filterType],
    queryFn: async () => {
      const params = new URLSearchParams()
      if (searchQuery) params.set('query', searchQuery)
      if (filterType !== 'all') params.set('memory_type', filterType)
      params.set('limit', '50')
      const res = await fetch(`http://localhost:8000/api/v1/memory/search?${params}`)
      return res.json()
    },
  })

  // Add memory mutation
  const addMemoryMutation = useMutation({
    mutationFn: async (data: { content: string; memory_type: string; importance: number }) => {
      const res = await fetch('http://localhost:8000/api/v1/memory', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      })
      return res.json()
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['memories'] })
      queryClient.invalidateQueries({ queryKey: ['memoryStats'] })
      setNewMemory({ content: '', type: 'fact', importance: 0.7 })
      setShowAddForm(false)
    },
  })

  // Delete memory mutation
  const deleteMemoryMutation = useMutation({
    mutationFn: async (id: string) => {
      await fetch(`http://localhost:8000/api/v1/memory/${id}`, { method: 'DELETE' })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['memories'] })
      queryClient.invalidateQueries({ queryKey: ['memoryStats'] })
    },
  })

  // Clear all memories mutation
  const clearAllMutation = useMutation({
    mutationFn: async () => {
      await fetch('http://localhost:8000/api/v1/memory/clear', { method: 'POST' })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['memories'] })
      queryClient.invalidateQueries({ queryKey: ['memoryStats'] })
    },
  })

  const memories = memoriesData?.memories || []
  const memoryTypes = ['all', 'fact', 'preference', 'summary', 'context', 'learned']

  const getTypeColor = (type: string) => {
    switch (type) {
      case 'fact': return 'bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200'
      case 'preference': return 'bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200'
      case 'summary': return 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200'
      case 'context': return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
      case 'learned': return 'bg-pink-100 text-pink-800 dark:bg-pink-900 dark:text-pink-200'
      default: return 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-200'
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <div className="flex items-center justify-between">
        <h3 className="text-xl font-semibold text-gray-800 dark:text-white">🧠 Long-Term Memory</h3>
        <button
          onClick={() => setShowAddForm(!showAddForm)}
          className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded-lg"
        >
          {showAddForm ? 'Cancel' : '+ Add Memory'}
        </button>
      </div>

      {/* Stats */}
      {stats && (
        <div className="grid grid-cols-4 gap-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
            <div className="text-2xl font-bold text-blue-600 dark:text-blue-400">{stats.total_memories}</div>
            <div className="text-sm text-gray-500 dark:text-gray-400">Total Memories</div>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
            <div className="text-2xl font-bold text-purple-600 dark:text-purple-400">{stats.by_type?.fact || 0}</div>
            <div className="text-sm text-gray-500 dark:text-gray-400">Facts</div>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
            <div className="text-2xl font-bold text-green-600 dark:text-green-400">{stats.by_type?.preference || 0}</div>
            <div className="text-sm text-gray-500 dark:text-gray-400">Preferences</div>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
            <div className="text-2xl font-bold text-yellow-600 dark:text-yellow-400">{stats.average_importance}</div>
            <div className="text-sm text-gray-500 dark:text-gray-400">Avg Importance</div>
          </div>
        </div>
      )}

      {/* Add Memory Form */}
      {showAddForm && (
        <div className="bg-white dark:bg-gray-800 rounded-lg p-4 border border-gray-200 dark:border-gray-700">
          <h4 className="font-medium text-gray-800 dark:text-white mb-4">Add New Memory</h4>
          <div className="space-y-4">
            <textarea
              value={newMemory.content}
              onChange={(e) => setNewMemory({ ...newMemory, content: e.target.value })}
              placeholder="Enter memory content (e.g., 'User prefers dark mode')"
              className="w-full px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200"
              rows={3}
            />
            <div className="flex gap-4">
              <select
                value={newMemory.type}
                onChange={(e) => setNewMemory({ ...newMemory, type: e.target.value })}
                className="px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200"
              >
                <option value="fact">Fact</option>
                <option value="preference">Preference</option>
                <option value="context">Context</option>
                <option value="learned">Learned</option>
              </select>
              <div className="flex items-center gap-2">
                <span className="text-sm text-gray-600 dark:text-gray-400">Importance:</span>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.1"
                  value={newMemory.importance}
                  onChange={(e) => setNewMemory({ ...newMemory, importance: parseFloat(e.target.value) })}
                  className="w-24"
                />
                <span className="text-sm font-mono text-gray-600 dark:text-gray-400">{newMemory.importance}</span>
              </div>
              <button
                onClick={() => addMemoryMutation.mutate({
                  content: newMemory.content,
                  memory_type: newMemory.type,
                  importance: newMemory.importance,
                })}
                disabled={!newMemory.content.trim() || addMemoryMutation.isPending}
                className="px-4 py-2 bg-green-600 hover:bg-green-700 text-white text-sm rounded-lg disabled:opacity-50"
              >
                {addMemoryMutation.isPending ? 'Saving...' : 'Save Memory'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Search and Filter */}
      <div className="flex gap-4">
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search memories..."
          className="flex-1 px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200"
        />
        <select
          value={filterType}
          onChange={(e) => setFilterType(e.target.value)}
          className="px-3 py-2 border border-gray-200 dark:border-gray-600 rounded-lg bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-200"
        >
          {memoryTypes.map((type) => (
            <option key={type} value={type}>
              {type === 'all' ? 'All Types' : type.charAt(0).toUpperCase() + type.slice(1)}
            </option>
          ))}
        </select>
      </div>

      {/* Memories List */}
      <div className="bg-white dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700">
        {isLoading ? (
          <div className="p-8 text-center text-gray-500 dark:text-gray-400">Loading memories...</div>
        ) : memories.length === 0 ? (
          <div className="p-8 text-center text-gray-500 dark:text-gray-400">
            No memories found. Start chatting and I'll remember important things about you!
          </div>
        ) : (
          <div className="divide-y divide-gray-200 dark:divide-gray-700">
            {memories.map((memory: MemoryItem) => (
              <div key={memory.id} className="p-4 hover:bg-gray-50 dark:hover:bg-gray-700/50">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <span className={`px-2 py-0.5 text-xs rounded-full ${getTypeColor(memory.memory_type)}`}>
                        {memory.memory_type}
                      </span>
                      <span className="text-xs text-gray-400">
                        Importance: {memory.importance.toFixed(1)}
                      </span>
                    </div>
                    <p className="text-gray-800 dark:text-gray-200">{memory.content}</p>
                    <div className="flex items-center gap-4 mt-2 text-xs text-gray-400">
                      <span>Created: {new Date(memory.created_at).toLocaleDateString()}</span>
                      <span>Source: {memory.source}</span>
                    </div>
                  </div>
                  <button
                    onClick={() => deleteMemoryMutation.mutate(memory.id)}
                    className="text-red-500 hover:text-red-600 text-sm"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Clear All */}
      <div className="bg-red-50 dark:bg-red-900/20 rounded-lg p-4 border border-red-200 dark:border-red-800">
        <h4 className="font-medium text-red-800 dark:text-red-200 mb-2">⚠️ Danger Zone</h4>
        <p className="text-sm text-red-600 dark:text-red-300 mb-3">
          Clear all memories. This cannot be undone.
        </p>
        <button
          onClick={() => {
            if (confirm('Are you sure you want to delete ALL memories? This cannot be undone.')) {
              clearAllMutation.mutate()
            }
          }}
          disabled={clearAllMutation.isPending}
          className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white text-sm rounded-lg disabled:opacity-50"
        >
          {clearAllMutation.isPending ? 'Clearing...' : 'Clear All Memories'}
        </button>
      </div>
    </div>
  )
}

export default SettingsPage
