/**
 * Header Component - Discord-style title bar with window controls
 */

import { useEffect } from 'react'
import { useAppStore } from '@/stores'
import { api } from '@/api'

export function Header() {
  const { currentView, setCurrentView, toggleSidebar, darkMode, setDarkMode, offlineStatus, setOfflineStatus } = useAppStore()

  // Fetch offline status on mount and periodically
  useEffect(() => {
    const fetchOfflineStatus = async () => {
      try {
        const status = await api.getOfflineStatus()
        setOfflineStatus(status)
      } catch (err) {
        // Server not reachable - assume offline
        setOfflineStatus({
          offline_mode: true,
          auto_detected: true,
          force_offline: false,
          last_network_check: new Date().toISOString(),
          features: {}
        })
      }
    }
    
    fetchOfflineStatus()
    const interval = setInterval(fetchOfflineStatus, 30000) // Check every 30s
    return () => clearInterval(interval)
  }, [setOfflineStatus])

  return (
    <header className="h-11 bg-[#1e1e2e]/80 backdrop-blur-xl border-b border-[#313244]/60 flex items-center justify-between px-3 drag-region select-none shadow-lg shadow-black/10">
      {/* Left - Logo & Title (draggable) */}
      <div className="flex items-center gap-2.5">
        {currentView !== 'chat' && (
          <button
            onClick={toggleSidebar}
            className="no-drag p-1.5 hover:bg-slate-700/50 rounded-lg transition-all duration-200 group"
            title="Toggle sidebar"
          >
            <svg className="w-4 h-4 text-slate-400 group-hover:text-slate-200 transition-colors" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
        )}
        <div className="flex items-center gap-2">
          <span className="text-lg drop-shadow-[0_0_8px_rgba(99,102,241,0.5)]">🧬</span>
          <h1 className="text-sm font-bold bg-gradient-to-r from-indigo-300 via-purple-300 to-pink-300 bg-clip-text text-transparent">HelixAI</h1>
        </div>
      </div>

      {/* Center - Navigation tabs (non-draggable) - VS Code inspired */}
      <nav className="no-drag flex items-center gap-0.5 bg-[#181825]/60 backdrop-blur-sm rounded-xl p-0.5 border border-[#313244]/40 shadow-inner">
        {[
          { key: 'chat', label: 'Chat'},
          { key: 'workflows', label: 'Workflows' },
          { key: 'plugins', label: 'Plugins' },
          { key: 'settings', label: 'Settings' },
        ].map(({ key, label}) => (
          <button
            key={key}
            onClick={() => setCurrentView(key as 'chat' | 'workflows' | 'plugins' | 'settings')}
            className={`
              px-3 py-1.5 text-xs font-semibold rounded-lg transition-all duration-200 flex items-center gap-1.5
              ${currentView === key
                ? 'bg-gradient-to-br from-indigo-500/25 to-purple-500/15 text-white shadow-lg shadow-indigo-500/20 border border-indigo-500/30'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-700/40'
              }
            `}
          >
            <span className={currentView === key ? 'drop-shadow-[0_0_4px_rgba(99,102,241,0.8)]' : ''}></span>
            {label}
          </button>
        ))}
      </nav>

      {/* Right - Actions (non-draggable) */}
      <div className="no-drag flex items-center gap-2">
        {/* Theme Toggle */}
        <button
          onClick={() => setDarkMode(!darkMode)}
          className="p-2 hover:bg-slate-700/50 rounded-lg transition-all duration-200 group"
          title={darkMode ? 'Light mode' : 'Dark mode'}
        >
          {darkMode ? (
            <svg className="w-4 h-4 text-amber-400 drop-shadow-[0_0_6px_rgba(251,191,36,0.6)] group-hover:scale-110 transition-transform" fill="currentColor" viewBox="0 0 20 20">
              <path fillRule="evenodd" d="M10 2a1 1 0 011 1v1a1 1 0 11-2 0V3a1 1 0 011-1zm4 8a4 4 0 11-8 0 4 4 0 018 0zm-.464 4.95l.707.707a1 1 0 001.414-1.414l-.707-.707a1 1 0 00-1.414 1.414zm2.12-10.607a1 1 0 010 1.414l-.706.707a1 1 0 11-1.414-1.414l.707-.707a1 1 0 011.414 0zM17 11a1 1 0 100-2h-1a1 1 0 100 2h1zm-7 4a1 1 0 011 1v1a1 1 0 11-2 0v-1a1 1 0 011-1zM5.05 6.464A1 1 0 106.465 5.05l-.708-.707a1 1 0 00-1.414 1.414l.707.707zm1.414 8.486l-.707.707a1 1 0 01-1.414-1.414l.707-.707a1 1 0 011.414 1.414zM4 11a1 1 0 100-2H3a1 1 0 000 2h1z" clipRule="evenodd" />
            </svg>
          ) : (
            <svg className="w-4 h-4 text-slate-400 group-hover:text-indigo-400 group-hover:scale-110 transition-all" fill="currentColor" viewBox="0 0 20 20">
              <path d="M17.293 13.293A8 8 0 016.707 2.707a8.001 8.001 0 1010.586 10.586z" />
            </svg>
          )}
        </button>

        {/* Status indicator - More polished */}
        {offlineStatus?.offline_mode ? (
          <div 
            className="flex items-center gap-2 px-2.5 py-1.5 bg-gradient-to-r from-amber-500/15 to-orange-500/10 rounded-lg border border-amber-500/30 backdrop-blur-sm"
            title="Offline Mode"
          >
            <div className="w-1.5 h-1.5 rounded-full bg-amber-400 shadow-[0_0_6px_rgba(251,191,36,0.6)] animate-pulse" />
            <span className="text-xs font-bold text-amber-300">Offline</span>
          </div>
        ) : (
          <div className="flex items-center gap-2 px-2.5 py-1.5 bg-gradient-to-r from-emerald-500/15 to-teal-500/10 rounded-lg border border-emerald-500/30 backdrop-blur-sm">
            <div className="relative w-1.5 h-1.5 rounded-full bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.8)]">
              <span className="absolute inset-0 rounded-full bg-emerald-400 animate-ping opacity-40"></span>
            </div>
            <span className="text-xs font-bold text-emerald-300">Online</span>
          </div>
        )}
      </div>
    </header>
  )
}

export default Header
