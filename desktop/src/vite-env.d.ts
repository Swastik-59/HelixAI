/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly DEV: boolean
  readonly PROD: boolean
  readonly MODE: string
  readonly VITE_API_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

// Electron API exposed via preload
interface ElectronAPI {
  // System info
  getPlatform: () => Promise<NodeJS.Platform>
  getVersion: () => Promise<string>
  isDarkMode: () => Promise<boolean>
  getSystemInfo: () => { platform: string; arch: string; version: string }
  
  // Window controls
  minimize: () => void
  maximize: () => void
  close: () => void
  
  // Theme
  onThemeChanged: (callback: (isDark: boolean) => void) => () => void
  onDarkModeChange: (callback: (isDark: boolean) => void) => void
  
  // Menu events
  onMenuNewWorkflow: (callback: () => void) => () => void
  onMenuSettings: (callback: () => void) => () => void
  onMenuViewWorkflows: (callback: () => void) => () => void
  onMenuViewWorkers: (callback: () => void) => () => void
  onMenuViewMetrics: (callback: () => void) => () => void
  onMenuNewChat: (callback: () => void) => void
  onMenuExport: (callback: () => void) => void
  
  // File operations
  saveFile: (options: { filename: string; content: string }) => Promise<boolean>
  readFile: () => Promise<{ filename: string; content: string } | null>
  
  // Utils
  notify: (title: string, body: string) => Promise<void>
  openExternal: (url: string) => Promise<void>
  openInBrowser: (url: string) => void
  
  // Config
  getOrchestratorUrl: () => Promise<string>
}

declare global {
  interface Window {
    electronAPI?: ElectronAPI
  }
}

// This export makes the file a module
export {}
