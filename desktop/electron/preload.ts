/**
 * HelixAI Desktop - Preload Script
 * 
 * Exposes safe APIs to the renderer process via contextBridge.
 * This is the bridge between Electron's main process and React.
 */

const { contextBridge, ipcRenderer } = require('electron')

// Helper to create event listeners with cleanup
function createEventListener(channel: string) {
  return (callback: (...args: unknown[]) => void) => {
    const handler = (_event: unknown, ...args: unknown[]) => callback(...args)
    ipcRenderer.on(channel, handler)
    // Return cleanup function
    return () => ipcRenderer.removeListener(channel, handler)
  }
}

// Expose protected methods to renderer
const electronAPI = {
  // App info
  getPlatform: () => ipcRenderer.invoke('app:getPlatform'),
  getVersion: () => ipcRenderer.invoke('app:getVersion'),
  isDarkMode: () => ipcRenderer.invoke('app:isDarkMode'),
  isDev: () => ipcRenderer.invoke('app:isDev'),
  getOrchestratorUrl: () => ipcRenderer.invoke('app:getOrchestratorUrl'),
  
  // Actions
  notify: (title: string, body: string) => 
    ipcRenderer.invoke('app:notify', { title, body }),
  openExternal: (url: string) => 
    ipcRenderer.invoke('app:openExternal', url),
  
  // Server management
  server: {
    getStatus: () => ipcRenderer.invoke('server:getStatus'),
    start: () => ipcRenderer.invoke('server:start'),
    stop: () => ipcRenderer.invoke('server:stop'),
    restart: () => ipcRenderer.invoke('server:restart'),
    onStatusChange: createEventListener('server:status'),
    onRestarting: createEventListener('server:restarting'),
  },
  
  // Event listeners
  onThemeChanged: createEventListener('theme:changed'),
  onMenuNewWorkflow: createEventListener('menu:new-workflow'),
  onMenuSettings: createEventListener('menu:settings'),
  onMenuViewWorkflows: createEventListener('menu:view-workflows'),
  onMenuViewWorkers: createEventListener('menu:view-workers'),
  onMenuViewMetrics: createEventListener('menu:view-metrics'),
}

contextBridge.exposeInMainWorld('electronAPI', electronAPI)
