/**
 * HelixAI Desktop - Main App Component
 */

import { useEffect } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useAppStore } from '@/stores'
import { useElectron } from '@/hooks'
import { Sidebar, Header } from '@/components/layout'
import { ChatPage } from '@/components/pages/ChatPage'
import { WorkflowsPage } from '@/components/pages/WorkflowsPage'
import { WorkersPage } from '@/components/pages/WorkersPage'
import { MetricsPage } from '@/components/pages/MetricsPage'
import { PluginsPage } from '@/components/pages/PluginsPage'
import { SettingsPage } from '@/components/pages/SettingsPage'
import MemoryBrowser from '@/components/pages/MemoryBrowser'
import { ToastProvider } from '@/components/ui'
import './index.css'

// Create Query Client - optimized for performance
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false, // Don't refetch on every focus change
      retry: 1,
      staleTime: 30000, // Data considered fresh for 30 seconds
      gcTime: 1000 * 60 * 10, // Keep in cache for 10 minutes
    },
  },
})

function AppContent() {
  const { currentView, darkMode } = useAppStore()
  useElectron() // Initialize electron hooks

  // Apply dark mode to document
  useEffect(() => {
    if (darkMode) {
      document.documentElement.classList.add('dark')
    } else {
      document.documentElement.classList.remove('dark')
    }
  }, [darkMode])

  // Render current view
  const renderView = () => {
    switch (currentView) {
      case 'chat':
        return <ChatPage />
      case 'workflows':
        return <WorkflowsPage />
      case 'workers':
        return <WorkersPage />
      case 'metrics':
        return <MetricsPage />
      case 'memory':
        return <MemoryBrowser />
      case 'plugins':
        return <PluginsPage />
      case 'settings':
        return <SettingsPage />
      default:
        return <ChatPage />
    }
  }

  return (
    <div className="h-screen flex bg-gradient-to-br from-[#1e1e2e] via-[#181825] to-[#11111b] text-slate-100 overflow-hidden">
      {/* Hide main sidebar when in chat view (chat has its own sidebar) */}
      {currentView !== 'chat' && <Sidebar />}
      <div className="flex-1 flex flex-col overflow-hidden">
        <Header />
        <main className="flex-1 overflow-hidden">{renderView()}</main>
      </div>
    </div>
  )
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AppContent />
      </ToastProvider>
    </QueryClientProvider>
  )
}

export default App
