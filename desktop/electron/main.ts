/**
 * HelixAI Desktop - Electron Main Process
 * 
 * Handles:
 * - Window management
 * - System tray
 * - IPC communication with renderer
 * - Native OS features
 * - Backend server lifecycle (production)
 */

import { app, BrowserWindow, shell, ipcMain, Tray, Menu, nativeTheme, Notification, dialog } from 'electron'
import { join, dirname } from 'path'
import { existsSync } from 'fs'
import { fileURLToPath } from 'url'
import { serverManager, ServerStatus } from './serverManager.js'

// ES Module dirname equivalent
const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

// Environment flags
const isDev = !app.isPackaged
const VITE_DEV_SERVER_URL = 'http://localhost:5173'

// Auto-start server in production (can be disabled with --no-server flag)
const autoStartServer = !isDev && !process.argv.includes('--no-server')

// Global references
let mainWindow: BrowserWindow | null = null
let tray: Tray | null = null
let serverStatus: ServerStatus | null = null

// Preload script path
const preload = join(__dirname, 'preload.js')

// Platform-specific window settings
const isLinux = process.platform === 'linux'
const isMac = process.platform === 'darwin'
const isWindows = process.platform === 'win32'

// Get icon path if it exists
function getIconPath(): string | undefined {
  const pngPath = join(__dirname, '../build/icon.png')
  const svgPath = join(__dirname, '../build/icon.svg')
  if (existsSync(pngPath)) return pngPath
  if (existsSync(svgPath)) return svgPath
  return undefined
}

/**
 * Create the main application window
 */
function createWindow() {
  const iconPath = getIconPath()
  
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 700,
    title: 'HelixAI',
    ...(iconPath && { icon: iconPath }),
    webPreferences: {
      preload,
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: false,
    },
    // Keep frame on Linux for window controls, hide on Mac/Windows
    frame: isLinux,
    titleBarStyle: isMac ? 'hiddenInset' : (isWindows ? 'hidden' : 'default'),
    titleBarOverlay: isWindows ? {
      color: '#1f2937',
      symbolColor: '#9ca3af',
      height: 40
    } : undefined,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#111827' : '#f9fafb',
    show: false, // Show when ready to prevent flash
    // Smoother rendering
    hasShadow: true,
  })

  // Show window when ready
  mainWindow.once('ready-to-show', () => {
    mainWindow?.show()
    // Hide the menu bar on Windows only (Linux keeps native controls)
    if (isWindows) {
      mainWindow?.setMenuBarVisibility(false)
      mainWindow?.setAutoHideMenuBar(true)
    }
    if (isDev) {
      mainWindow?.webContents.openDevTools()
    }
  })

  // Handle external links
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url)
    return { action: 'deny' }
  })

  // Load the app
  if (isDev) {
    mainWindow.loadURL(VITE_DEV_SERVER_URL)
  } else {
    mainWindow.loadFile(join(__dirname, '../dist/index.html'))
  }

  // Handle window close
  mainWindow.on('close', (event) => {
    if (process.platform === 'darwin') {
      event.preventDefault()
      mainWindow?.hide()
    }
  })

  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

/**
 * Create system tray with menu
 */
function createTray() {
  const iconPath = getIconPath()
  
  if (!iconPath) {
    console.log('Tray icon not found, skipping tray creation')
    return
  }
  
  try {
    tray = new Tray(iconPath)
  } catch {
    // Fallback if icon creation fails
    console.log('Failed to create tray, skipping')
    return
  }

  const contextMenu = Menu.buildFromTemplate([
    {
      label: 'Show HelixAI',
      click: () => {
        mainWindow?.show()
        mainWindow?.focus()
      }
    },
    { type: 'separator' },
    {
      label: 'Quick Actions',
      submenu: [
        {
          label: 'New Workflow',
          accelerator: 'CmdOrCtrl+N',
          click: () => {
            mainWindow?.webContents.send('menu:new-workflow')
            mainWindow?.show()
          }
        },
        {
          label: 'View Workers',
          click: () => {
            mainWindow?.webContents.send('menu:view-workers')
            mainWindow?.show()
          }
        }
      ]
    },
    { type: 'separator' },
    {
      label: 'Server Status',
      enabled: false
    },
    { type: 'separator' },
    {
      label: 'Quit',
      accelerator: 'CmdOrCtrl+Q',
      click: () => {
        app.quit()
      }
    }
  ])

  tray.setToolTip('HelixAI Desktop')
  tray.setContextMenu(contextMenu)

  tray.on('click', () => {
    mainWindow?.show()
    mainWindow?.focus()
  })
}

/**
 * Setup IPC handlers for renderer communication
 */
function setupIPC() {
  // Get platform info
  ipcMain.handle('app:getPlatform', () => process.platform)
  
  // Get app version
  ipcMain.handle('app:getVersion', () => app.getVersion())
  
  // Check if dark mode
  ipcMain.handle('app:isDarkMode', () => nativeTheme.shouldUseDarkColors)
  
  // Check if running in dev mode
  ipcMain.handle('app:isDev', () => isDev)
  
  // Show native notification
  ipcMain.handle('app:notify', (_, { title, body }) => {
    if (Notification.isSupported()) {
      new Notification({ title, body }).show()
    }
  })

  // Open external URL
  ipcMain.handle('app:openExternal', (_, url: string) => {
    shell.openExternal(url)
  })

  // Get orchestrator URL from env or default
  ipcMain.handle('app:getOrchestratorUrl', () => {
    return process.env.HELIXAI_ORCHESTRATOR_URL || 'http://localhost:8000'
  })

  // Server management IPC
  ipcMain.handle('server:getStatus', () => serverStatus)
  
  ipcMain.handle('server:start', async () => {
    await serverManager.startAll()
    return serverStatus
  })
  
  ipcMain.handle('server:stop', async () => {
    await serverManager.stopAll()
    return serverStatus
  })
  
  ipcMain.handle('server:restart', async () => {
    await serverManager.restartAll()
    return serverStatus
  })

  // Theme change listener
  nativeTheme.on('updated', () => {
    mainWindow?.webContents.send('theme:changed', nativeTheme.shouldUseDarkColors)
  })
}

/**
 * Setup application menu
 */
function setupMenu() {
  const template: Electron.MenuItemConstructorOptions[] = [
    {
      label: 'File',
      submenu: [
        {
          label: 'New Workflow',
          accelerator: 'CmdOrCtrl+N',
          click: () => mainWindow?.webContents.send('menu:new-workflow')
        },
        { type: 'separator' },
        {
          label: 'Settings',
          accelerator: 'CmdOrCtrl+,',
          click: () => mainWindow?.webContents.send('menu:settings')
        },
        { type: 'separator' },
        { role: 'quit' }
      ]
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        { role: 'selectAll' }
      ]
    },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        { role: 'toggleDevTools' },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        { type: 'separator' },
        {
          label: 'Workflows',
          accelerator: 'CmdOrCtrl+1',
          click: () => mainWindow?.webContents.send('menu:view-workflows')
        },
        {
          label: 'Workers',
          accelerator: 'CmdOrCtrl+2',
          click: () => mainWindow?.webContents.send('menu:view-workers')
        },
        {
          label: 'Metrics',
          accelerator: 'CmdOrCtrl+3',
          click: () => mainWindow?.webContents.send('menu:view-metrics')
        }
      ]
    },
    {
      label: 'Window',
      submenu: [
        { role: 'minimize' },
        { role: 'zoom' },
        { type: 'separator' },
        { role: 'close' }
      ]
    },
    {
      label: 'Help',
      submenu: [
        {
          label: 'Documentation',
          click: () => shell.openExternal('https://github.com/your-repo/helixai')
        },
        {
          label: 'Report Issue',
          click: () => shell.openExternal('https://github.com/your-repo/helixai/issues')
        }
      ]
    }
  ]

  // macOS specific menu adjustments
  if (process.platform === 'darwin') {
    template.unshift({
      label: app.name,
      submenu: [
        { role: 'about' },
        { type: 'separator' },
        { role: 'services' },
        { type: 'separator' },
        { role: 'hide' },
        { role: 'hideOthers' },
        { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' }
      ]
    })
  }

  const menu = Menu.buildFromTemplate(template)
  Menu.setApplicationMenu(menu)
}

/**
 * Start the backend server and workers
 */
async function startBackendServer(): Promise<void> {
  console.log('[Main] Starting backend server...')
  
  // Listen for status updates
  serverManager.on('status', (status: ServerStatus) => {
    serverStatus = status
    mainWindow?.webContents.send('server:status', status)
    updateTrayMenu()
  })

  try {
    await serverManager.startAll()
    console.log('[Main] Backend server started successfully')
  } catch (error) {
    console.error('[Main] Failed to start backend server:', error)
    
    // Show error dialog to user
    dialog.showErrorBox(
      'Server Start Error',
      `Failed to start the HelixAI backend server.\n\nPlease ensure:\n` +
      `1. Redis is running (docker-compose up -d redis)\n` +
      `2. PostgreSQL is running (docker-compose up -d postgres)\n` +
      `3. Python dependencies are installed\n\n` +
      `You can start the server manually using: ./start.sh`
    )
  }
}

/**
 * Update tray menu with current server status
 */
function updateTrayMenu(): void {
  if (!tray) return

  const statusText = serverStatus?.orchestrator === 'running' 
    ? '🟢 Server Running' 
    : serverStatus?.orchestrator === 'error'
    ? '🔴 Server Error'
    : '⚪ Server Stopped'

  const contextMenu = Menu.buildFromTemplate([
    {
      label: 'Show HelixAI',
      click: () => {
        mainWindow?.show()
        mainWindow?.focus()
      }
    },
    { type: 'separator' },
    {
      label: statusText,
      enabled: false
    },
    {
      label: 'Restart Server',
      click: async () => {
        mainWindow?.webContents.send('server:restarting')
        await serverManager.restartAll()
      }
    },
    { type: 'separator' },
    {
      label: 'Quick Actions',
      submenu: [
        {
          label: 'New Workflow',
          accelerator: 'CmdOrCtrl+N',
          click: () => {
            mainWindow?.webContents.send('menu:new-workflow')
            mainWindow?.show()
          }
        },
        {
          label: 'View Workers',
          click: () => {
            mainWindow?.webContents.send('menu:view-workers')
            mainWindow?.show()
          }
        }
      ]
    },
    { type: 'separator' },
    {
      label: 'Quit',
      accelerator: 'CmdOrCtrl+Q',
      click: () => {
        app.quit()
      }
    }
  ])

  tray.setContextMenu(contextMenu)
}

// App lifecycle
app.whenReady().then(async () => {
  setupIPC()
  setupMenu()
  createWindow()
  createTray()

  // Start backend server in production mode
  if (autoStartServer) {
    // Give the window a moment to show loading state
    setTimeout(() => startBackendServer(), 1000)
  }

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    } else {
      mainWindow?.show()
    }
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

app.on('before-quit', async () => {
  // Stop backend server before quitting
  if (autoStartServer) {
    console.log('[Main] Stopping backend server before quit...')
    await serverManager.stopAll()
  }
  tray?.destroy()
})

// Security: Prevent new window creation
app.on('web-contents-created', (_, contents) => {
  contents.on('will-navigate', (event) => {
    event.preventDefault()
  })
})
