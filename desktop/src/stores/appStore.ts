/**
 * HelixAI Global Store
 * 
 * Zustand store for managing application state.
 */

import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { Workflow, Worker, AppSettings, OfflineStatus } from '@/types'

interface AppState {
  // UI State
  currentView: 'chat' | 'workflows' | 'workers' | 'metrics' | 'settings' | 'memory' | 'plugins'
  selectedWorkflowId: string | null
  selectedTaskId: string | null
  sidebarOpen: boolean
  darkMode: boolean
  
  // Data
  workflows: Workflow[]
  workers: Worker[]
  
  // Connection
  isConnected: boolean
  connectionError: string | null
  
  // Offline Status
  offlineStatus: OfflineStatus | null
  
  // Settings
  settings: AppSettings
  
  // Actions
  setCurrentView: (view: AppState['currentView']) => void
  setSelectedWorkflow: (id: string | null) => void
  setSelectedTask: (id: string | null) => void
  toggleSidebar: () => void
  setDarkMode: (dark: boolean) => void
  
  setWorkflows: (workflows: Workflow[]) => void
  updateWorkflow: (workflow: Workflow) => void
  removeWorkflow: (id: string) => void
  
  setWorkers: (workers: Worker[]) => void
  updateWorker: (worker: Worker) => void
  
  setConnected: (connected: boolean, error?: string) => void
  updateSettings: (settings: Partial<AppSettings>) => void
  setOfflineStatus: (status: OfflineStatus | null) => void
}

const defaultSettings: AppSettings = {
  orchestratorUrl: 'http://localhost:8000',
  theme: 'system',
  notifications: true,
  autoRefresh: true,
  refreshInterval: 5000,
}

export const useAppStore = create<AppState>()(
  persist(
    (set) => ({
      // Initial state
      currentView: 'chat',
      selectedWorkflowId: null,
      selectedTaskId: null,
      sidebarOpen: true,
      darkMode: false,
      
      workflows: [],
      workers: [],
      
      isConnected: false,
      connectionError: null,
      
      offlineStatus: null,
      
      settings: defaultSettings,
      
      // Actions
      setCurrentView: (view) => set({ currentView: view }),
      
      setSelectedWorkflow: (id) => set({ selectedWorkflowId: id, selectedTaskId: null }),
      
      setSelectedTask: (id) => set({ selectedTaskId: id }),
      
      toggleSidebar: () => set((state) => ({ sidebarOpen: !state.sidebarOpen })),
      
      setDarkMode: (dark) => set({ darkMode: dark }),
      
      setWorkflows: (workflows) => set({ workflows }),
      
      updateWorkflow: (workflow) => set((state) => ({
        workflows: state.workflows.map((w) => 
          w.id === workflow.id ? workflow : w
        ),
      })),
      
      removeWorkflow: (id) => set((state) => ({
        workflows: state.workflows.filter((w) => w.id !== id),
        selectedWorkflowId: state.selectedWorkflowId === id ? null : state.selectedWorkflowId,
      })),
      
      setWorkers: (workers) => set({ workers }),
      
      updateWorker: (worker) => set((state) => ({
        workers: state.workers.map((w) => 
          w.worker_id === worker.worker_id ? worker : w
        ),
      })),
      
      setConnected: (connected, error) => set({ 
        isConnected: connected, 
        connectionError: error || null 
      }),
      
      updateSettings: (newSettings) => set((state) => ({
        settings: { ...state.settings, ...newSettings },
      })),
      
      setOfflineStatus: (status) => set({ offlineStatus: status }),
    }),
    {
      name: 'helixai-storage',
      partialize: (state) => ({
        settings: state.settings,
        darkMode: state.darkMode,
        sidebarOpen: state.sidebarOpen,
      }),
    }
  )
)

export default useAppStore
