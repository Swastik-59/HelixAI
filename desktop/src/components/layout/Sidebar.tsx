/**
 * Sidebar Component - Modern design
 */

import { useAppStore } from '@/stores'
import { useWorkflows, useWorkers, useHealth } from '@/hooks'

const navItems = [
  { id: 'chat', label: 'Chat', icon: '💬', description: 'Talk with HelixAI' },
  { id: 'workflows', label: 'Workflows', icon: '🔀', description: 'View task graphs' },
  { id: 'workers', label: 'Workers', icon: '⚡', description: 'Agent status' },
  { id: 'memory', label: 'Memory', icon: '💾', description: 'Long-term memory' },
  { id: 'plugins', label: 'Plugins', icon: '🔌', description: 'Extend functionality' },
  { id: 'metrics', label: 'Metrics', icon: '📊', description: 'Performance stats' },
  { id: 'settings', label: 'Settings', icon: '⚙️', description: 'Configuration' },
] as const

export function Sidebar() {
  const { currentView, setCurrentView, sidebarOpen } = useAppStore()
  const { data: workflows } = useWorkflows()
  const { data: workers } = useWorkers()
  const { data: health, isError } = useHealth()

  const workflowCount = workflows?.length || 0
  const workerCount = workers?.length || 0
  const isConnected = health?.status === 'healthy'

  if (!sidebarOpen) {
    return null
  }

  return (
    <aside className="w-60 bg-[#1e1e2e]/95 backdrop-blur-xl border-r border-[#313244]/80 flex flex-col text-slate-100 shadow-2xl shadow-black/40 transition-all duration-300">
      {/* Logo - Discord-inspired header */}
      <div className="p-4 border-b border-[#313244]/60">
        <div className="flex items-center gap-3 group cursor-pointer hover:opacity-90 transition-opacity">
          <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-indigo-500 via-purple-500 to-pink-500 flex items-center justify-center shadow-lg shadow-indigo-500/30 group-hover:shadow-indigo-500/50 transition-all duration-300 group-hover:scale-105">
            <span className="text-xl">🧬</span>
          </div>
          <div>
            <h1 className="text-base font-bold bg-gradient-to-r from-indigo-300 via-purple-300 to-pink-300 bg-clip-text text-transparent">
              HelixAI
            </h1>
            <p className="text-xs text-slate-500 font-medium">
              AI Orchestration
            </p>
          </div>
        </div>
      </div>

      {/* Connection Status - More compact and elegant */}
      <div className="px-3 py-2.5 mx-3 mt-3 rounded-xl bg-gradient-to-br from-slate-800/40 to-slate-800/20 backdrop-blur-sm border border-slate-700/30 hover:border-slate-700/50 transition-all duration-200">
        <div className="flex items-center gap-2.5">
          <div className={`relative w-2 h-2 rounded-full ${
            isConnected
              ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.6)]'
              : isError
              ? 'bg-red-400 shadow-[0_0_8px_rgba(248,113,113,0.6)]'
              : 'bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.6)] animate-pulse'
          }`}>
            {isConnected && (
              <span className="absolute inset-0 rounded-full bg-emerald-400 animate-ping opacity-40"></span>
            )}
          </div>
          <span className="text-sm font-semibold text-slate-100">
            {isConnected ? 'Connected' : isError ? 'Disconnected' : 'Connecting'}
          </span>
          {isConnected && workerCount > 0 && (
            <span className="ml-auto text-xs text-slate-400 bg-slate-700/50 px-2 py-0.5 rounded-md font-medium">
              {workerCount}
            </span>
          )}
        </div>
      </div>

      {/* Navigation - Discord-style with better hover states */}
      <nav className="flex-1 p-2.5 space-y-0.5 mt-2 overflow-y-auto">
        {navItems.map((item) => (
          <button
            key={item.id}
            onClick={() => setCurrentView(item.id)}
            className={`
              w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-left
              transition-all duration-200 group relative overflow-hidden
              ${
                currentView === item.id
                  ? 'bg-gradient-to-r from-indigo-500/20 via-purple-500/15 to-transparent text-white shadow-md shadow-indigo-500/10'
                  : 'hover:bg-slate-800/60 text-slate-300 hover:text-white'
              }
            `}
          >
            {/* Active indicator */}
            {currentView === item.id && (
              <div className="absolute left-0 top-1/2 -translate-y-1/2 w-1 h-8 bg-gradient-to-b from-indigo-400 to-purple-400 rounded-r-full shadow-lg shadow-indigo-500/50" />
            )}
            
            <span className={`text-xl transition-all duration-200 ${
              currentView === item.id 
                ? 'scale-110 drop-shadow-[0_0_8px_rgba(99,102,241,0.5)]' 
                : 'group-hover:scale-105'
            }`}>
              {item.icon}
            </span>
            <div className="flex-1 min-w-0">
              <span className={`font-semibold text-sm block truncate ${
                currentView === item.id ? 'text-white' : 'text-slate-200'
              }`}>
                {item.label}
              </span>
              {currentView !== item.id && (
                <span className="text-xs text-slate-500 group-hover:text-slate-400 transition-colors truncate block">
                  {item.description}
                </span>
              )}
            </div>
            {item.id === 'workflows' && workflowCount > 0 && (
              <span className="text-xs bg-indigo-500/30 text-indigo-200 px-2 py-0.5 rounded-full font-bold border border-indigo-500/40 shadow-sm">
                {workflowCount}
              </span>
            )}
            {item.id === 'workers' && workerCount > 0 && (
              <span className="text-xs bg-emerald-500/30 text-emerald-200 px-2 py-0.5 rounded-full font-bold border border-emerald-500/40 shadow-sm">
                {workerCount}
              </span>
            )}
          </button>
        ))}
      </nav>

      {/* Footer - Cleaner design */}
      <div className="p-3.5 border-t border-[#313244]/50 text-xs">
        <div className="flex items-center justify-between text-slate-400 hover:text-slate-300 transition-colors">
          <span className="font-semibold bg-gradient-to-r from-slate-400 to-slate-500 bg-clip-text text-transparent">v0.1.0</span>
          <div className="flex items-center gap-1.5 bg-slate-800/40 px-2 py-1 rounded-md">
            <div className="w-1.5 h-1.5 rounded-full bg-emerald-400 shadow-[0_0_4px_rgba(52,211,153,0.6)]"></div>
            <span className="font-medium text-slate-300">Local LLM</span>
          </div>
        </div>
      </div>
    </aside>
  )
}

export default Sidebar
