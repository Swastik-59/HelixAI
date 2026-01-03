/**
 * HelixAI Desktop - Server Manager
 * 
 * Manages the lifecycle of the Python backend server and workers.
 * Handles spawning, monitoring, and graceful shutdown.
 */

import { spawn, ChildProcess, exec } from 'child_process'
import { join, dirname } from 'path'
import { existsSync } from 'fs'
import { app } from 'electron'
import { EventEmitter } from 'events'
import { fileURLToPath } from 'url'

// ESM compatibility: Define __dirname for ES modules
const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

export interface ServerStatus {
  orchestrator: 'stopped' | 'starting' | 'running' | 'error'
  workers: {
    dummy: 'stopped' | 'starting' | 'running' | 'error'
    llm: 'stopped' | 'starting' | 'running' | 'error'
    rag: 'stopped' | 'starting' | 'running' | 'error'
    tools: 'stopped' | 'starting' | 'running' | 'error'
    voice: 'stopped' | 'starting' | 'running' | 'error'
  }
  redis: 'unknown' | 'running' | 'stopped'
  postgres: 'unknown' | 'running' | 'stopped'
}

export class ServerManager extends EventEmitter {
  private orchestratorProcess: ChildProcess | null = null
  private workerProcesses: Map<string, ChildProcess> = new Map()
  private status: ServerStatus = {
    orchestrator: 'stopped',
    workers: {
      dummy: 'stopped',
      llm: 'stopped',
      rag: 'stopped',
      tools: 'stopped',
      voice: 'stopped',
    },
    redis: 'unknown',
    postgres: 'unknown',
  }
  
  private readonly isDev: boolean
  private readonly resourcesPath: string
  private readonly pythonPath: string
  private healthCheckInterval: NodeJS.Timeout | null = null

  constructor() {
    super()
    this.isDev = !app.isPackaged
    
    // In production, resources are in the app's resources folder
    // In dev, use the project root
    if (this.isDev) {
      this.resourcesPath = join(__dirname, '..', '..')
      this.pythonPath = process.platform === 'win32' ? 'python' : 'python3'
    } else {
      this.resourcesPath = join(process.resourcesPath, 'backend')
      // Use bundled Python or system Python
      this.pythonPath = this.findPython()
    }
  }

  /**
   * Find Python executable
   */
  private findPython(): string {
    const isWin = process.platform === 'win32'
    
    // Check for bundled Python in resources (future enhancement)
    const bundledPython = isWin 
      ? join(process.resourcesPath, 'python', 'python.exe')
      : join(process.resourcesPath, 'python', 'bin', 'python3')
    
    if (existsSync(bundledPython)) {
      return bundledPython
    }
    
    // Fall back to system Python
    return isWin ? 'python' : 'python3'
  }

  /**
   * Get virtual environment Python path
   */
  private getVenvPython(): string {
    const isWin = process.platform === 'win32'
    const venvPath = join(this.resourcesPath, 'venv')
    
    if (existsSync(venvPath)) {
      return isWin 
        ? join(venvPath, 'Scripts', 'python.exe')
        : join(venvPath, 'bin', 'python')
    }
    
    return this.pythonPath
  }

  /**
   * Get current server status
   */
  getStatus(): ServerStatus {
    return { ...this.status }
  }

  /**
   * Start all backend services
   */
  async startAll(): Promise<void> {
    console.log('[ServerManager] Starting all services...')
    
    // Check dependencies first
    await this.checkDependencies()
    
    // Start orchestrator
    await this.startOrchestrator()
    
    // Wait for orchestrator to be ready
    await this.waitForOrchestrator()
    
    // Start workers
    await this.startWorkers()
    
    // Start health check interval
    this.startHealthChecks()
    
    console.log('[ServerManager] All services started')
    this.emit('status', this.status)
  }

  /**
   * Check if external dependencies (Redis, Postgres) are available
   */
  private async checkDependencies(): Promise<void> {
    // Check Redis
    try {
      await this.execCommand('redis-cli ping')
      this.status.redis = 'running'
    } catch {
      this.status.redis = 'stopped'
      console.warn('[ServerManager] Redis is not running')
    }

    // Check Postgres
    try {
      await this.execCommand('pg_isready -h localhost -p 5432')
      this.status.postgres = 'running'
    } catch {
      this.status.postgres = 'stopped'
      console.warn('[ServerManager] PostgreSQL is not running')
    }

    this.emit('status', this.status)
  }

  /**
   * Execute a command and return output
   */
  private execCommand(cmd: string): Promise<string> {
    return new Promise((resolve, reject) => {
      exec(cmd, { timeout: 5000 }, (error, stdout, stderr) => {
        if (error) {
          reject(new Error(stderr || error.message))
        } else {
          resolve(stdout)
        }
      })
    })
  }

  /**
   * Start the orchestrator (FastAPI server)
   */
  private async startOrchestrator(): Promise<void> {
    if (this.orchestratorProcess) {
      console.log('[ServerManager] Orchestrator already running')
      return
    }

    this.status.orchestrator = 'starting'
    this.emit('status', this.status)

    const pythonPath = this.getVenvPython()
    const args = [
      '-m', 'uvicorn',
      'orchestrator.main:app',
      '--host', '0.0.0.0',
      '--port', '8000',
    ]

    console.log(`[ServerManager] Starting orchestrator: ${pythonPath} ${args.join(' ')}`)

    this.orchestratorProcess = spawn(pythonPath, args, {
      cwd: this.resourcesPath,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })

    this.orchestratorProcess.stdout?.on('data', (data: Buffer) => {
      console.log(`[Orchestrator] ${data.toString().trim()}`)
    })

    this.orchestratorProcess.stderr?.on('data', (data: Buffer) => {
      console.error(`[Orchestrator] ${data.toString().trim()}`)
    })

    this.orchestratorProcess.on('error', (err) => {
      console.error('[ServerManager] Orchestrator failed to start:', err)
      this.status.orchestrator = 'error'
      this.emit('status', this.status)
    })

    this.orchestratorProcess.on('exit', (code) => {
      console.log(`[ServerManager] Orchestrator exited with code ${code}`)
      this.orchestratorProcess = null
      this.status.orchestrator = code === 0 ? 'stopped' : 'error'
      this.emit('status', this.status)
    })
  }

  /**
   * Wait for orchestrator to be ready
   */
  private async waitForOrchestrator(maxWaitMs = 30000): Promise<void> {
    const startTime = Date.now()
    const checkInterval = 500

    while (Date.now() - startTime < maxWaitMs) {
      try {
        const response = await fetch('http://localhost:8000/health')
        if (response.ok) {
          this.status.orchestrator = 'running'
          this.emit('status', this.status)
          console.log('[ServerManager] Orchestrator is ready')
          return
        }
      } catch {
        // Not ready yet
      }
      await new Promise(resolve => setTimeout(resolve, checkInterval))
    }

    console.error('[ServerManager] Orchestrator failed to start in time')
    this.status.orchestrator = 'error'
    this.emit('status', this.status)
  }

  /**
   * Start all workers
   */
  private async startWorkers(): Promise<void> {
    const workers = [
      { name: 'dummy', module: 'workers.dummy_worker.dummy_worker' },
      { name: 'llm', module: 'workers.llm_worker.llm_worker' },
      { name: 'rag', module: 'workers.rag_worker.rag_worker' },
      { name: 'tools', module: 'workers.tools_worker.tool_worker' },
      { name: 'voice', module: 'workers.voice_worker.voice_worker' },
    ]

    for (const worker of workers) {
      await this.startWorker(worker.name, worker.module)
    }
  }

  /**
   * Start a single worker
   */
  private async startWorker(name: string, module: string): Promise<void> {
    if (this.workerProcesses.has(name)) {
      console.log(`[ServerManager] Worker ${name} already running`)
      return
    }

    const statusKey = name as keyof ServerStatus['workers']
    this.status.workers[statusKey] = 'starting'
    this.emit('status', this.status)

    const pythonPath = this.getVenvPython()
    const args = ['-m', module]

    console.log(`[ServerManager] Starting worker ${name}: ${pythonPath} ${args.join(' ')}`)

    const workerProcess = spawn(pythonPath, args, {
      cwd: this.resourcesPath,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })

    this.workerProcesses.set(name, workerProcess)

    workerProcess.stdout?.on('data', (data: Buffer) => {
      console.log(`[Worker:${name}] ${data.toString().trim()}`)
      // Detect successful startup
      if (data.toString().includes('Worker will listen to stream') || 
          data.toString().includes('started successfully')) {
        this.status.workers[statusKey] = 'running'
        this.emit('status', this.status)
      }
    })

    workerProcess.stderr?.on('data', (data: Buffer) => {
      console.error(`[Worker:${name}] ${data.toString().trim()}`)
    })

    workerProcess.on('error', (err) => {
      console.error(`[ServerManager] Worker ${name} failed to start:`, err)
      this.status.workers[statusKey] = 'error'
      this.workerProcesses.delete(name)
      this.emit('status', this.status)
    })

    workerProcess.on('exit', (code) => {
      console.log(`[ServerManager] Worker ${name} exited with code ${code}`)
      this.workerProcesses.delete(name)
      this.status.workers[statusKey] = code === 0 ? 'stopped' : 'error'
      this.emit('status', this.status)
    })

    // Give it a moment to start
    await new Promise(resolve => setTimeout(resolve, 1000))
    
    if (this.status.workers[statusKey] === 'starting') {
      this.status.workers[statusKey] = 'running'
      this.emit('status', this.status)
    }
  }

  /**
   * Start periodic health checks
   */
  private startHealthChecks(): void {
    if (this.healthCheckInterval) return

    this.healthCheckInterval = setInterval(async () => {
      try {
        const response = await fetch('http://localhost:8000/health')
        const wasRunning = this.status.orchestrator === 'running'
        this.status.orchestrator = response.ok ? 'running' : 'error'
        
        if (wasRunning !== (this.status.orchestrator === 'running')) {
          this.emit('status', this.status)
        }
      } catch {
        if (this.status.orchestrator === 'running') {
          this.status.orchestrator = 'error'
          this.emit('status', this.status)
        }
      }
    }, 10000) // Check every 10 seconds
  }

  /**
   * Stop all backend services
   */
  async stopAll(): Promise<void> {
    console.log('[ServerManager] Stopping all services...')

    // Stop health checks
    if (this.healthCheckInterval) {
      clearInterval(this.healthCheckInterval)
      this.healthCheckInterval = null
    }

    // Stop workers first
    const stopPromises: Promise<void>[] = []
    
    this.workerProcesses.forEach((proc, name) => {
      stopPromises.push(this.stopProcess(proc, name))
    })
    
    await Promise.all(stopPromises)
    this.workerProcesses.clear()

    // Stop orchestrator
    if (this.orchestratorProcess) {
      await this.stopProcess(this.orchestratorProcess, 'orchestrator')
      this.orchestratorProcess = null
    }

    // Reset status
    this.status = {
      orchestrator: 'stopped',
      workers: {
        dummy: 'stopped',
        llm: 'stopped',
        rag: 'stopped',
        tools: 'stopped',
        voice: 'stopped',
      },
      redis: this.status.redis,
      postgres: this.status.postgres,
    }

    this.emit('status', this.status)
    console.log('[ServerManager] All services stopped')
  }

  /**
   * Gracefully stop a process
   */
  private async stopProcess(proc: ChildProcess, name: string): Promise<void> {
    return new Promise((resolve) => {
      if (!proc || proc.killed) {
        resolve()
        return
      }

      const timeout = setTimeout(() => {
        console.log(`[ServerManager] Force killing ${name}`)
        proc.kill('SIGKILL')
        resolve()
      }, 5000)

      proc.once('exit', () => {
        clearTimeout(timeout)
        resolve()
      })

      console.log(`[ServerManager] Sending SIGTERM to ${name}`)
      proc.kill('SIGTERM')
    })
  }

  /**
   * Restart all services
   */
  async restartAll(): Promise<void> {
    await this.stopAll()
    await new Promise(resolve => setTimeout(resolve, 1000))
    await this.startAll()
  }
}

// Singleton instance
export const serverManager = new ServerManager()
