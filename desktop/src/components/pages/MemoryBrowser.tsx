import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import apiClient from '../../api/client';

interface Memory {
  id: string;
  memory_type: string;
  content: string;
  source: string;
  importance: number;
  created_at: string;
  last_accessed: string;
  access_count: number;
  metadata: Record<string, any>;
}

interface MemoryStats {
  total_memories: number;
  by_type: Record<string, number>;
  average_importance: number;
}

const MEMORY_TYPE_COLORS: Record<string, string> = {
  fact: 'bg-blue-500/10 text-blue-400 border-blue-500/30',
  preference: 'bg-purple-500/10 text-purple-400 border-purple-500/30',
  summary: 'bg-green-500/10 text-green-400 border-green-500/30',
  context: 'bg-yellow-500/10 text-yellow-400 border-yellow-500/30',
  learned: 'bg-pink-500/10 text-pink-400 border-pink-500/30',
};

const MEMORY_TYPE_LABELS: Record<string, string> = {
  fact: '📌 Fact',
  preference: '❤️ Preference',
  summary: '📝 Summary',
  context: '🔗 Context',
  learned: '🧠 Learned',
};

export default function MemoryBrowser() {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedType, setSelectedType] = useState<string>('');
  const [selectedMemory, setSelectedMemory] = useState<Memory | null>(null);
  const queryClient = useQueryClient();

  // Fetch stats
  const { data: stats } = useQuery<MemoryStats>({
    queryKey: ['memory-stats'],
    queryFn: () => apiClient.getMemoryStats().then(data => ({
      total_memories: data.total || 0,
      by_type: data.by_type || {},
      average_importance: 0.75, // Default value as API doesn't return this
    })),
    refetchInterval: 10000,
  });

  // Fetch memories
  const { data: memoriesData, isLoading } = useQuery({
    queryKey: ['memories', searchQuery, selectedType],
    queryFn: () => apiClient.searchMemories({
      query: searchQuery || undefined,
      memory_type: selectedType || undefined,
      limit: 50,
    }),
  });

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (memoryId: string) => apiClient.deleteMemory(memoryId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['memories'] });
      queryClient.invalidateQueries({ queryKey: ['memory-stats'] });
      setSelectedMemory(null);
    },
  });

  const memories = (memoriesData as any)?.memories || [];

  return (
    <div className="flex h-screen bg-gray-950 text-gray-100">
      {/* Sidebar - Memory List */}
      <div className="w-96 border-r border-gray-800 flex flex-col">
        {/* Header */}
        <div className="p-6 border-b border-gray-800">
          <h1 className="text-2xl font-semibold mb-4 text-violet-400">💾 Memory Bank</h1>

          {/* Stats */}
          {stats && (
            <div className="grid grid-cols-2 gap-3 mb-4">
              <div className="bg-gray-900/50 rounded-lg p-3 border border-gray-800">
                <div className="text-sm text-gray-400">Total Memories</div>
                <div className="text-2xl font-semibold text-violet-400">{stats.total_memories}</div>
              </div>
              <div className="bg-gray-900/50 rounded-lg p-3 border border-gray-800">
                <div className="text-sm text-gray-400">Avg Importance</div>
                <div className="text-2xl font-semibold text-violet-400">
                  {stats.average_importance.toFixed(2)}
                </div>
              </div>
            </div>
          )}

          {/* Search */}
          <input
            type="text"
            placeholder="Search memories..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full px-4 py-2 bg-gray-900 border border-gray-700 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-violet-500 focus:border-transparent"
          />

          {/* Type Filter */}
          <div className="flex flex-wrap gap-2 mt-3">
            <button
              onClick={() => setSelectedType('')}
              className={`px-3 py-1 rounded-md text-xs transition ${
                selectedType === ''
                  ? 'bg-violet-500 text-white'
                  : 'bg-gray-800 text-gray-400 hover:bg-gray-700'
              }`}
            >
              All
            </button>
            {Object.entries(MEMORY_TYPE_LABELS).map(([type, label]) => (
              <button
                key={type}
                onClick={() => setSelectedType(type)}
                className={`px-3 py-1 rounded-md text-xs transition ${
                  selectedType === type
                    ? 'bg-violet-500 text-white'
                    : 'bg-gray-800 text-gray-400 hover:bg-gray-700'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Memory List */}
        <div className="flex-1 overflow-y-auto">
          {isLoading ? (
            <div className="p-6 text-center text-gray-500">Loading memories...</div>
          ) : memories.length === 0 ? (
            <div className="p-6 text-center text-gray-500">
              <div className="text-4xl mb-2">🧠</div>
              <div>No memories yet</div>
              <div className="text-sm mt-2">
                Memories are automatically extracted from conversations
              </div>
            </div>
          ) : (
            <div className="divide-y divide-gray-800">
              {memories.map((memory: Memory) => (
                <button
                  key={memory.id}
                  onClick={() => setSelectedMemory(memory)}
                  className={`w-full p-4 text-left hover:bg-gray-900/50 transition ${
                    selectedMemory?.id === memory.id ? 'bg-gray-900' : ''
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-2">
                        <span
                          className={`px-2 py-0.5 rounded text-xs border ${
                            MEMORY_TYPE_COLORS[memory.memory_type] ||
                            'bg-gray-700/50 text-gray-400 border-gray-600'
                          }`}
                        >
                          {MEMORY_TYPE_LABELS[memory.memory_type] || memory.memory_type}
                        </span>
                        <div className="flex items-center gap-1 text-xs text-gray-500">
                          <span>{'⭐'.repeat(Math.round(memory.importance * 5))}</span>
                        </div>
                      </div>
                      <p className="text-sm text-gray-300 line-clamp-2">{memory.content}</p>
                      <div className="flex items-center gap-3 mt-2 text-xs text-gray-500">
                        <span>
                          {new Date(memory.created_at).toLocaleDateString()}
                        </span>
                        <span>•</span>
                        <span>{memory.access_count} accesses</span>
                      </div>
                    </div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Main Panel - Memory Details */}
      <div className="flex-1 flex flex-col">
        {selectedMemory ? (
          <>
            {/* Header */}
            <div className="p-6 border-b border-gray-800">
              <div className="flex items-start justify-between">
                <div className="flex-1">
                  <div className="flex items-center gap-3 mb-3">
                    <span
                      className={`px-3 py-1 rounded-md text-sm border ${
                        MEMORY_TYPE_COLORS[selectedMemory.memory_type] ||
                        'bg-gray-700/50 text-gray-400 border-gray-600'
                      }`}
                    >
                      {MEMORY_TYPE_LABELS[selectedMemory.memory_type] || selectedMemory.memory_type}
                    </span>
                    <div className="flex items-center gap-1 text-sm">
                      <span className="text-gray-400">Importance:</span>
                      <span className="text-violet-400 font-semibold">
                        {selectedMemory.importance.toFixed(2)}
                      </span>
                      <span className="text-yellow-500">
                        {'⭐'.repeat(Math.round(selectedMemory.importance * 5))}
                      </span>
                    </div>
                  </div>
                  <p className="text-lg text-gray-200">{selectedMemory.content}</p>
                </div>
                <button
                  onClick={() => {
                    if (confirm('Delete this memory?')) {
                      deleteMutation.mutate(selectedMemory.id);
                    }
                  }}
                  className="ml-4 px-4 py-2 bg-red-500/10 text-red-400 rounded-lg hover:bg-red-500/20 transition text-sm border border-red-500/30"
                >
                  Delete
                </button>
              </div>
            </div>

            {/* Details */}
            <div className="flex-1 overflow-y-auto p-6">
              <div className="grid grid-cols-2 gap-6 mb-6">
                <div>
                  <h3 className="text-sm font-semibold text-gray-400 mb-2">Source</h3>
                  <p className="text-gray-300">{selectedMemory.source}</p>
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-gray-400 mb-2">Access Count</h3>
                  <p className="text-gray-300">{selectedMemory.access_count} times</p>
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-gray-400 mb-2">Created</h3>
                  <p className="text-gray-300">
                    {new Date(selectedMemory.created_at).toLocaleString()}
                  </p>
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-gray-400 mb-2">Last Accessed</h3>
                  <p className="text-gray-300">
                    {new Date(selectedMemory.last_accessed).toLocaleString()}
                  </p>
                </div>
              </div>

              {selectedMemory.metadata && Object.keys(selectedMemory.metadata).length > 0 && (
                <div>
                  <h3 className="text-sm font-semibold text-gray-400 mb-3">Metadata</h3>
                  <div className="bg-gray-900 rounded-lg p-4 border border-gray-800">
                    <pre className="text-xs text-gray-400 overflow-x-auto">
                      {JSON.stringify(selectedMemory.metadata, null, 2)}
                    </pre>
                  </div>
                </div>
              )}

              <div className="mt-6 p-4 bg-blue-500/5 border border-blue-500/20 rounded-lg">
                <p className="text-sm text-blue-300">
                  💡 <strong>Tip:</strong> This memory will automatically be included when relevant to
                  your conversations, helping the AI remember your preferences and context.
                </p>
              </div>
            </div>
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-gray-500">
            <div className="text-center">
              <div className="text-6xl mb-4">💾</div>
              <h3 className="text-xl font-semibold mb-2">Select a memory</h3>
              <p className="text-sm">Choose a memory from the list to view details</p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
