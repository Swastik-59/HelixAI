/**
 * Hook for Electron IPC communication
 */

import { useEffect, useCallback, useState } from 'react'
import { useAppStore } from '@/stores'

export function useElectron() {
  const setDarkMode = useAppStore((state) => state.setDarkMode)
  const setCurrentView = useAppStore((state) => state.setCurrentView)
  const [platform, setPlatform] = useState<NodeJS.Platform>('linux')
  const [version, setVersion] = useState<string>('0.0.0')

  // Check if running in Electron
  const isElectron = typeof window !== 'undefined' && !!window.electronAPI

  // Initialize platform info
  useEffect(() => {
    if (!isElectron || !window.electronAPI) return

    window.electronAPI.getPlatform().then(setPlatform)
    window.electronAPI.getVersion().then(setVersion)
    window.electronAPI.isDarkMode().then(setDarkMode)
  }, [isElectron, setDarkMode])

  // Setup event listeners
  useEffect(() => {
    if (!isElectron || !window.electronAPI) return

    const cleanups: (() => void)[] = []

    // Theme change
    cleanups.push(
      window.electronAPI.onThemeChanged((isDark: boolean) => {
        setDarkMode(isDark)
      })
    )

    // Menu events
    cleanups.push(
      window.electronAPI.onMenuNewWorkflow(() => {
        setCurrentView('workflows')
        // Could trigger modal here
      })
    )

    cleanups.push(
      window.electronAPI.onMenuSettings(() => {
        setCurrentView('settings')
      })
    )

    cleanups.push(
      window.electronAPI.onMenuViewWorkflows(() => {
        setCurrentView('workflows')
      })
    )

    cleanups.push(
      window.electronAPI.onMenuViewWorkers(() => {
        setCurrentView('workers')
      })
    )

    cleanups.push(
      window.electronAPI.onMenuViewMetrics(() => {
        setCurrentView('metrics')
      })
    )

    return () => {
      cleanups.forEach((cleanup) => cleanup())
    }
  }, [isElectron, setDarkMode, setCurrentView])

  // Notification helper
  const notify = useCallback(
    async (title: string, body: string) => {
      if (isElectron && window.electronAPI) {
        await window.electronAPI.notify(title, body)
      } else if ('Notification' in window) {
        new Notification(title, { body })
      }
    },
    [isElectron]
  )

  // Open external URL
  const openExternal = useCallback(
    async (url: string) => {
      if (isElectron && window.electronAPI) {
        await window.electronAPI.openExternal(url)
      } else {
        window.open(url, '_blank')
      }
    },
    [isElectron]
  )

  return {
    isElectron,
    platform,
    version,
    notify,
    openExternal,
  }
}

export default useElectron
