/**
 * Plugins Page - Manage HelixAI plugins
 */

import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api'

interface Plugin {
  metadata: {
    name: string
    display_name: string
    version: string
    author: string
    description: string
    plugin_type: string
    icon?: string
    homepage?: string
  }
  status: {
    status: string
    error?: string
    loaded_at?: string
    enabled_at?: string
  }
}

export function PluginsPage() {
  const queryClient = useQueryClient()
  const [selectedPlugin, setSelectedPlugin] = useState<string | null>(null)

  const { data: pluginsData, isLoading } = useQuery({
    queryKey: ['plugins'],
    queryFn: async () => {
      const response = await fetch(`${api.getBaseUrl()}/api/v1/plugins`)
      if (!response.ok) throw new Error('Failed to fetch plugins')
      return response.json()
    },
    refetchInterval: 10000,
  })

  const discoverMutation = useMutation({
    mutationFn: async () => {
      const response = await fetch(`${api.getBaseUrl()}/api/v1/plugins/discover`, {
        method: 'POST',
      })
      if (!response.ok) throw new Error('Failed to discover plugins')
      return response.json()
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['plugins'] })
    },
  })

  const actionMutation = useMutation({
    mutationFn: async ({ name, action }: { name: string; action: string }) => {
      const response = await fetch(`${api.getBaseUrl()}/api/v1/plugins/${name}/action`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      })
      if (!response.ok) throw new Error(`Failed to ${action} plugin`)
      return response.json()
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['plugins'] })
    },
  })

  const plugins = pluginsData?.plugins || []
  const enabledCount = pluginsData?.enabled_count || 0

  if (isLoading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-32 bg-gray-200 dark:bg-gray-700 rounded-lg" />
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 h-full overflow-auto">
      <div className="max-w-6xl mx-auto">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold text-gray-800 dark:text-white">🔌 Plugins</h1>
            <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
              {plugins.length} plugins ({enabledCount} enabled)
            </p>
          </div>
          <button
            onClick={() => discoverMutation.mutate()}
            disabled={discoverMutation.isPending}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg disabled:opacity-50 transition-colors"
          >
            {discoverMutation.isPending ? 'Discovering...' : '🔍 Discover Plugins'}
          </button>
        </div>

        {plugins.length === 0 ? (
          <div className="text-center py-16">
            <div className="text-6xl mb-4">🔌</div>
            <h2 className="text-xl font-semibold text-gray-800 dark:text-white mb-2">
              No Plugins Found
            </h2>
            <p className="text-gray-600 dark:text-gray-400 mb-6">
              Add plugins to the <code className="px-2 py-1 bg-gray-100 dark:bg-gray-800 rounded">plugins/custom/</code> directory
            </p>
            <button
              onClick={() => discoverMutation.mutate()}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg"
            >
              Scan for Plugins
            </button>
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {plugins.map((plugin: Plugin) => (
              <PluginCard
                key={plugin.metadata.name}
                plugin={plugin}
                onToggle={(action) =>
                  actionMutation.mutate({ name: plugin.metadata.name, action })
                }
                onSelect={() => setSelectedPlugin(plugin.metadata.name)}
                isProcessing={actionMutation.isPending}
              />
            ))}
          </div>
        )}

        {/* Plugin Details Modal */}
        {selectedPlugin && (
          <PluginDetailsModal
            pluginName={selectedPlugin}
            onClose={() => setSelectedPlugin(null)}
          />
        )}
      </div>
    </div>
  )
}

function PluginCard({
  plugin,
  onToggle,
  onSelect,
  isProcessing,
}: {
  plugin: Plugin
  onToggle: (action: string) => void
  onSelect: () => void
  isProcessing: boolean
}) {
  const { metadata, status } = plugin
  const isEnabled = status.status === 'enabled'
  const hasError = status.status === 'error'

  const typeColors: Record<string, string> = {
    tool: 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300',
    worker: 'bg-purple-100 dark:bg-purple-900/30 text-purple-700 dark:text-purple-300',
    llm_provider: 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300',
    middleware: 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-300',
    integration: 'bg-pink-100 dark:bg-pink-900/30 text-pink-700 dark:text-pink-300',
  }

  return (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-4 shadow-sm hover:shadow-md transition-shadow">
      {/* Header */}
      <div className="flex items-start justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className="text-2xl">{metadata.icon || '🔧'}</span>
          <div>
            <h3 className="font-semibold text-gray-800 dark:text-white">
              {metadata.display_name}
            </h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              v{metadata.version}
            </p>
          </div>
        </div>
        <button
          onClick={() => onToggle(isEnabled ? 'disable' : 'enable')}
          disabled={isProcessing || hasError}
          className={`px-3 py-1 rounded text-xs font-medium transition-colors disabled:opacity-50 ${
            isEnabled
              ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300 hover:bg-green-200'
              : 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400 hover:bg-gray-200'
          }`}
        >
          {isEnabled ? '● Enabled' : '○ Disabled'}
        </button>
      </div>

      {/* Description */}
      <p className="text-sm text-gray-600 dark:text-gray-400 mb-3 line-clamp-2">
        {metadata.description}
      </p>

      {/* Metadata */}
      <div className="flex items-center justify-between text-xs">
        <span className={`px-2 py-1 rounded ${typeColors[metadata.plugin_type]}`}>
          {metadata.plugin_type}
        </span>
        <button
          onClick={onSelect}
          className="text-blue-600 dark:text-blue-400 hover:underline"
        >
          Details →
        </button>
      </div>

      {/* Error */}
      {hasError && status.error && (
        <div className="mt-3 p-2 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded text-xs text-red-700 dark:text-red-300">
          ⚠️ {status.error}
        </div>
      )}
    </div>
  )
}

function PluginDetailsModal({
  pluginName,
  onClose,
}: {
  pluginName: string
  onClose: () => void
}) {
  const { data, isLoading } = useQuery({
    queryKey: ['plugin', pluginName],
    queryFn: async () => {
      const response = await fetch(`${api.getBaseUrl()}/api/v1/plugins/${pluginName}`)
      if (!response.ok) throw new Error('Failed to fetch plugin details')
      return response.json()
    },
  })

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
      <div className="bg-white dark:bg-gray-800 rounded-lg max-w-2xl w-full max-h-[80vh] overflow-hidden shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-gray-200 dark:border-gray-700">
          <h2 className="text-xl font-semibold text-gray-800 dark:text-white">
            Plugin Details
          </h2>
          <button
            onClick={onClose}
            className="text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200"
          >
            ✕
          </button>
        </div>

        {/* Content */}
        <div className="p-6 overflow-y-auto max-h-[calc(80vh-80px)]">
          {isLoading ? (
            <div className="animate-pulse space-y-4">
              <div className="h-4 bg-gray-200 dark:bg-gray-700 rounded w-3/4" />
              <div className="h-4 bg-gray-200 dark:bg-gray-700 rounded w-1/2" />
            </div>
          ) : data ? (
            <div className="space-y-6">
              {/* Metadata */}
              <div>
                <h3 className="text-lg font-semibold text-gray-800 dark:text-white mb-3">
                  {data.metadata.icon} {data.metadata.display_name}
                </h3>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <span className="text-gray-500 dark:text-gray-400">Name:</span>
                    <code className="ml-2 px-2 py-0.5 bg-gray-100 dark:bg-gray-700 rounded">
                      {data.metadata.name}
                    </code>
                  </div>
                  <div>
                    <span className="text-gray-500 dark:text-gray-400">Version:</span>
                    <span className="ml-2 text-gray-800 dark:text-gray-200">
                      {data.metadata.version}
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-500 dark:text-gray-400">Author:</span>
                    <span className="ml-2 text-gray-800 dark:text-gray-200">
                      {data.metadata.author}
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-500 dark:text-gray-400">Type:</span>
                    <span className="ml-2 text-gray-800 dark:text-gray-200">
                      {data.metadata.plugin_type}
                    </span>
                  </div>
                </div>
              </div>

              {/* Description */}
              <div>
                <h4 className="font-medium text-gray-800 dark:text-white mb-2">
                  Description
                </h4>
                <p className="text-sm text-gray-600 dark:text-gray-400">
                  {data.metadata.description}
                </p>
              </div>

              {/* Status */}
              <div>
                <h4 className="font-medium text-gray-800 dark:text-white mb-2">Status</h4>
                <div className="bg-gray-50 dark:bg-gray-900 p-3 rounded">
                  <div className="flex items-center justify-between text-sm">
                    <span className="text-gray-600 dark:text-gray-400">State:</span>
                    <span className={`px-2 py-1 rounded text-xs font-medium ${
                      data.status.status === 'enabled'
                        ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300'
                        : 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400'
                    }`}>
                      {data.status.status}
                    </span>
                  </div>
                  {data.status.loaded_at && (
                    <div className="flex items-center justify-between text-sm mt-2">
                      <span className="text-gray-600 dark:text-gray-400">Loaded:</span>
                      <span className="text-gray-800 dark:text-gray-200">
                        {new Date(data.status.loaded_at).toLocaleString()}
                      </span>
                    </div>
                  )}
                </div>
              </div>

              {/* README */}
              {data.readme && data.readme !== 'No documentation available.' && (
                <div>
                  <h4 className="font-medium text-gray-800 dark:text-white mb-2">
                    Documentation
                  </h4>
                  <div className="prose dark:prose-invert max-w-none text-sm bg-gray-50 dark:bg-gray-900 p-4 rounded">
                    <pre className="whitespace-pre-wrap">{data.readme}</pre>
                  </div>
                </div>
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export default PluginsPage
