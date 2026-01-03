/**
 * ChatPage - ChatGPT-style Chat Interface
 * 
 * This is the MAIN user interface for HelixAI.
 * Users interact through natural chat - all orchestration is hidden.
 * Supports file uploads for RAG (Retrieval Augmented Generation).
 */

import { useState, useRef, useEffect, useCallback } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api'
import { useAppStore } from '@/stores'
import { useToast, MarkdownRenderer, VoiceInput, DiscussionPanel } from '@/components/ui'
import type { Discussion } from '@/types'

interface Message {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  status?: 'sending' | 'streaming' | 'complete' | 'error'
  timestamp: Date
  attachments?: UploadedFile[]
  downloads?: DownloadableFile[]
  reasoningSteps?: ReasoningStep[]
  model?: string  // LLM model name (e.g., "llama3", "qwen2")
  provider?: string  // LLM provider (e.g., "ollama", "openai")
  images?: Array<{id: string, name: string, preview: string}>  // Vision images
  audioBase64?: string  // TTS audio for voice playback
}

interface ReasoningStep {
  id: string
  type: string
  status: 'pending' | 'queued' | 'running' | 'completed' | 'failed'
  label: string
  summary?: string
  model?: string  // Model used for this step
  provider?: string
}

interface DownloadableFile {
  filename: string
  content: string
  preview: string
}

interface ChatHistory {
  id: string
  title: string
  lastMessage: string
  timestamp: Date
  messages: Message[]  // Store the actual messages
}

interface UploadedFile {
  id: string
  name: string
  size: number
  status: 'uploading' | 'uploaded' | 'error'
}

interface RAGDocument {
  id: string
  doc_id?: string  // Legacy field
  filename: string
  chunk_count: number
  collection?: string
}

// LocalStorage keys (for current session only, history is in DB)
const STORAGE_KEYS = {
  MESSAGES: 'helixai_messages',
  CURRENT_CHAT: 'helixai_current_chat',
  CURRENT_SESSION: 'helixai_current_session',
}

export function ChatPage() {
  // Offline status from global store
  const offlineStatus = useAppStore((state) => state.offlineStatus)
  
  // Toast notifications
  const toast = useToast()
  
  // Current chat messages (localStorage for current session only)
  const [messages, setMessages] = useState<Message[]>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEYS.MESSAGES)
      if (saved) {
        const parsed = JSON.parse(saved)
        return parsed.map((m: Message) => ({ ...m, timestamp: new Date(m.timestamp) }))
      }
    } catch (e) { console.error('Failed to load messages:', e) }
    return []
  })
  
  // Chat history from database - use query data directly to avoid state sync issues
  const [localChatHistory] = useState<ChatHistory[]>([])
  
  const [currentChatId, setCurrentChatId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(STORAGE_KEYS.CURRENT_CHAT)
    } catch (e) { return null }
  })
  
  // Session ID for saving to database (different from workflow chat_id)
  // Persisted to localStorage to prevent duplicate sessions on re-mount
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(STORAGE_KEYS.CURRENT_SESSION)
    } catch (e) { return null }
  })

  const [input, setInput] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [pendingFiles, setPendingFiles] = useState<UploadedFile[]>([])
  const [showDocuments, setShowDocuments] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [showSettings, setShowSettings] = useState(false)
  const [showSlashMenu, setShowSlashMenu] = useState(false)
  const [slashFilter, setSlashFilter] = useState('')
  const [selectedSlashIndex, setSelectedSlashIndex] = useState(0)
  
  // Multi-model discussion state
  const [showDiscussion, setShowDiscussion] = useState(false)
  const [discussionId, setDiscussionId] = useState<string | null>(null)
  const [discussionMode, setDiscussionMode] = useState<'debate' | 'consensus' | 'review' | 'round_robin' | 'expert_panel'>('consensus')
  
  const [usageStats, setUsageStats] = useState(() => {
    try {
      const saved = localStorage.getItem('helixai_usage_stats')
      return saved ? JSON.parse(saved) : { queries: 0, searches: 0, scrapes: 0, chats: 0 }
    } catch { return { queries: 0, searches: 0, scrapes: 0, chats: 0 } }
  })
  const [isDarkMode, setIsDarkMode] = useState(() => {
    if (typeof window !== 'undefined') {
      return document.documentElement.classList.contains('dark')
    }
    return false
  })
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const imageInputRef = useRef<HTMLInputElement>(null)
  const [pendingImages, setPendingImages] = useState<Array<{id: string, name: string, path: string, preview: string}>>([])  

  // Slash commands (with offline awareness)
  const slashCommands = [
    // Web & Research
    { cmd: '/search', description: 'Search the web', icon: '🔍', transform: (q: string) => `search the web for ${q}`, requiresOnline: true },
    { cmd: '/reddit', description: 'Search Reddit', icon: '🔸', transform: (q: string) => `search reddit for ${q}`, requiresOnline: true },
    { cmd: '/scrape', description: 'Scrape a URL', icon: '🌐', transform: (q: string) => `scrape this website: ${q}`, requiresOnline: true },
    // Code & Execution
    { cmd: '/code', description: 'Write code', icon: '💻', transform: (q: string) => `write code for: ${q}`, requiresOnline: false },
    { cmd: '/run', description: 'Run Python code', icon: '▶️', transform: (q: string) => `run this python code: ${q}`, requiresOnline: false },
    { cmd: '/shell', description: 'Run shell command', icon: '🖥️', transform: (q: string) => `run this shell command: ${q}`, requiresOnline: false },
    // File Operations
    { cmd: '/read', description: 'Read a file', icon: '📖', transform: (q: string) => `read the file: ${q}`, requiresOnline: false },
    { cmd: '/write', description: 'Write to a file', icon: '✏️', transform: (q: string) => `write to file: ${q}`, requiresOnline: false },
    { cmd: '/list', description: 'List files in directory', icon: '📁', transform: (q: string) => `list files in: ${q}`, requiresOnline: false },
    { cmd: '/find', description: 'Find files by pattern', icon: '🔎', transform: (q: string) => `find files matching: ${q}`, requiresOnline: false },
    // Analysis
    { cmd: '/summarize', description: 'Summarize text/URL', icon: '📝', transform: (q: string) => `summarize: ${q}`, requiresOnline: false },
    { cmd: '/explain', description: 'Explain a concept', icon: '💡', transform: (q: string) => `explain in detail: ${q}`, requiresOnline: false },
    { cmd: '/train', description: 'Extract training data', icon: '🧠', transform: (q: string) => `extract training data from: ${q}`, requiresOnline: false },
    // Multi-Model Discussion
    { cmd: '/discuss', description: 'Multi-model discussion', icon: '🤝', transform: (q: string) => q, requiresOnline: false, isDiscussion: true },
    { cmd: '/debate', description: 'Models debate topic', icon: '⚔️', transform: (q: string) => q, requiresOnline: false, isDiscussion: true, mode: 'debate' },
    { cmd: '/panel', description: 'Expert panel discussion', icon: '👥', transform: (q: string) => q, requiresOnline: false, isDiscussion: true, mode: 'expert_panel' },
  ]

  // Save usage stats
  useEffect(() => {
    localStorage.setItem('helixai_usage_stats', JSON.stringify(usageStats))
  }, [usageStats])

  // Persist current messages to localStorage
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEYS.MESSAGES, JSON.stringify(messages))
    } catch (e) { console.error('Failed to save messages:', e) }
  }, [messages])

  // Persist chat history to localStorage
  // Persist current chat ID
  useEffect(() => {
    try {
      if (currentChatId) {
        localStorage.setItem(STORAGE_KEYS.CURRENT_CHAT, currentChatId)
      } else {
        localStorage.removeItem(STORAGE_KEYS.CURRENT_CHAT)
      }
    } catch (e) { console.error('Failed to save current chat:', e) }
  }, [currentChatId])

  // Persist current session ID to prevent duplicate sessions on remount
  useEffect(() => {
    try {
      if (currentSessionId) {
        localStorage.setItem(STORAGE_KEYS.CURRENT_SESSION, currentSessionId)
      } else {
        localStorage.removeItem(STORAGE_KEYS.CURRENT_SESSION)
      }
    } catch (e) { console.error('Failed to save current session:', e) }
  }, [currentSessionId])

  // Load chat history from database (using ChatSessions, not workflows)
  const { data: queryChatHistory, refetch: refetchSessions, isLoading: isLoadingSessions } = useQuery({
    queryKey: ['chat-sessions'],
    queryFn: async () => {
      try {
        // Use listChatSessions which queries actual saved conversations
        const response = await api.listChatSessions(50)
        const chats = response.sessions.map(s => ({
          id: s.id,
          title: s.title.slice(0, 40) + (s.title.length > 40 ? '...' : ''),
          lastMessage: s.last_message_preview || '',
          timestamp: new Date(s.created_at),
          messages: (s.messages || []).map((m: any) => ({
            id: m.id,
            role: m.role,
            content: m.content,
            timestamp: new Date(m.timestamp),
            status: 'complete' as const,
            downloads: m.downloads,
          }))
        }))
        return chats
      } catch (e) {
        console.error('Failed to load chat sessions:', e)
        return []
      }
    },
    refetchOnWindowFocus: false,
    staleTime: 30000,  // Keep data fresh for 30 seconds
    gcTime: 300000,    // Keep in cache for 5 minutes
  })
  
  // Combine query data with any local additions
  const chatHistory = queryChatHistory || localChatHistory

  // Fetch uploaded RAG documents
  const { data: ragDocuments, refetch: refetchDocs } = useQuery({
    queryKey: ['rag-documents'],
    queryFn: async () => {
      try {
        const response = await fetch('http://localhost:8000/api/v1/rag/documents')
        if (!response.ok) throw new Error('Failed to fetch documents')
        return (await response.json()) as { documents: RAGDocument[] }
      } catch (e) {
        console.error('Failed to fetch RAG documents:', e)
        return { documents: [] }
      }
    },
    staleTime: 60000, // Cache for 1 minute
    refetchInterval: false, // Don't auto-refetch, only on demand
  })

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // Auto-save chat to database when streaming completes
  const prevIsStreaming = useRef(isStreaming)
  useEffect(() => {
    // Save when streaming finishes (was streaming, now not streaming)
    if (prevIsStreaming.current && !isStreaming && messages.length > 0) {
      const doSave = async () => {
        try {
          // Prepare messages for DB
          const title = messages[0]?.content.slice(0, 50) || 'New Chat'
          const messagesForDB = messages.map(m => ({
            id: m.id,
            role: m.role,
            content: m.content,
            timestamp: m.timestamp.toISOString(),
            downloads: m.downloads,
          }))
          
          const response = await api.saveChatSession({
            session_id: currentSessionId || undefined,  // Use session ID, not workflow ID
            title,
            messages: messagesForDB,
          })
          
          // Update session ID if this was a new session
          if (!currentSessionId && response.id) {
            setCurrentSessionId(response.id)
          }
          
          // Refresh sidebar
          refetchSessions()
        } catch (e) {
          console.error('Failed to auto-save chat:', e)
        }
      }
      doSave()
    }
    prevIsStreaming.current = isStreaming
  }, [isStreaming, messages, currentSessionId, refetchSessions])

  // Auto-resize textarea and detect slash commands
  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = e.target.value
    setInput(value)
    e.target.style.height = 'auto'
    e.target.style.height = `${Math.min(e.target.scrollHeight, 200)}px`
    
    // Detect slash command at start of input
    if (value.startsWith('/')) {
      const filter = value.slice(1).toLowerCase()
      setSlashFilter(filter)
      setShowSlashMenu(true)
      setSelectedSlashIndex(0)
    } else {
      setShowSlashMenu(false)
      setSlashFilter('')
    }
  }

  // Get filtered slash commands
  const filteredCommands = slashCommands.filter(c => 
    c.cmd.toLowerCase().includes('/' + slashFilter) || 
    c.description.toLowerCase().includes(slashFilter)
  )

  // Track the pending assistant message ID for immediate feedback
  const pendingAssistantId = useRef<string | null>(null)

  // Send message mutation
  const sendMessage = useMutation({
    mutationFn: async ({ message, images }: { message: string; images: Array<{id: string, name: string, path: string, preview: string}> }) => {
      const imageAttachments = images.map(img => ({
        id: img.id,
        path: img.path,
        type: 'image',
        filename: img.name
      }))
      
      console.log('📎 Sending with images:', imageAttachments)
      
      return await api.sendChatMessage(
        message,
        messages
          .filter(m => m.role !== 'system')
          .map(m => ({ role: m.role, content: m.content })),
        imageAttachments.length > 0 ? imageAttachments : undefined,
      )
    },
    onMutate: () => {
      // Immediately show "thinking" placeholder before API responds
      setIsStreaming(true)
      const assistantMsgId = `assistant-${Date.now()}`
      pendingAssistantId.current = assistantMsgId
      setMessages(prev => [...prev, {
        id: assistantMsgId,
        role: 'assistant',
        content: '',
        status: 'streaming',
        timestamp: new Date(),
        reasoningSteps: [{ id: 'planning', type: 'planning', status: 'running', label: '🧠 Planning response...' }],
      }])
    },
    onSuccess: async (data) => {
      setCurrentChatId(data.chat_id)
      // Update placeholder to show workflow is ready, then start streaming
      if (pendingAssistantId.current) {
        setMessages(prev => prev.map(m =>
          m.id === pendingAssistantId.current
            ? { ...m, reasoningSteps: [{ id: 'executing', type: 'executing', status: 'running', label: '⚡ Executing tasks...' }] }
            : m
        ))
      }
      // Start streaming the response (reuse existing assistant message)
      streamResponse(data.chat_id, pendingAssistantId.current)
    },
    onError: (error: Error) => {
      setIsStreaming(false)
      setMessages(prev => prev.map(m => 
        m.id === pendingAssistantId.current
          ? { ...m, status: 'error', content: `Error: ${error.message}`, reasoningSteps: undefined }
          : m
      ))
      pendingAssistantId.current = null
    },
  })

  // Stream response from SSE endpoint with polling fallback
  const streamResponse = useCallback(async (chatId: string, existingMsgId?: string | null) => {
    setIsStreaming(true)
    
    // Use existing message ID if provided (from immediate placeholder), otherwise create new
    const assistantMsgId = existingMsgId || `assistant-${Date.now()}`
    if (!existingMsgId) {
      // Only add placeholder if we don't already have one
      setMessages(prev => [...prev, {
        id: assistantMsgId,
        role: 'assistant',
        content: '',
        status: 'streaming',
        timestamp: new Date(),
      }])
    }

    // Try SSE first, fall back to polling if it fails
    let usePolling = false
    let pendingTokens = ''
    let tokenFlushTimeout: ReturnType<typeof setTimeout> | null = null
    let inactivityTimeout: ReturnType<typeof setTimeout> | null = null
    
    // Batch token updates to reduce React re-renders (flush every 50ms or on buffer size)
    const flushTokens = () => {
      if (pendingTokens) {
        const tokensToFlush = pendingTokens
        pendingTokens = ''
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, content: m.content + tokensToFlush }
            : m
        ))
      }
      tokenFlushTimeout = null
    }
    
    try {
      // Use EventSource for SSE
      const streamUrl = api.getChatStreamUrl(chatId)
      console.log('Connecting to SSE:', streamUrl)
      const eventSource = new EventSource(streamUrl)

      const clearInactivityTimeout = () => {
        if (inactivityTimeout) {
          clearTimeout(inactivityTimeout)
          inactivityTimeout = null
        }
      }

      const resetInactivityTimeout = () => {
        clearInactivityTimeout()
        // If the stream goes quiet for too long, fall back to polling.
        inactivityTimeout = setTimeout(() => {
          console.log('SSE inactive, switching to polling')
          if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
          flushTokens()
          eventSource.close()
          usePolling = true
          pollForResponse(chatId, assistantMsgId)
        }, 20000)
      }
      
      // Set a timeout - if no message in 10 seconds, switch to polling
      const sseTimeout = setTimeout(() => {
        console.log('SSE timeout after 10s, switching to polling')
        clearInactivityTimeout()
        if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
        flushTokens()
        eventSource.close()
        usePolling = true
        pollForResponse(chatId, assistantMsgId)
      }, 10000)
      
      eventSource.onmessage = (event) => {
        clearTimeout(sseTimeout) // SSE is working, cancel the timeout
        resetInactivityTimeout()
        try {
          const data = JSON.parse(event.data)
          
          switch (data.type) {
            case 'model_info':
              // Model info at start of stream
              console.log(`🤖 Model: ${data.model} (${data.provider})`)
              setMessages(prev => prev.map(m =>
                m.id === assistantMsgId
                  ? { ...m, model: data.model, provider: data.provider }
                  : m
              ))
              break
            
            case 'token':
              // Batch tokens to reduce re-renders
              pendingTokens += data.token
              // Capture model from token if available
              if (data.model) {
                setMessages(prev => prev.map(m =>
                  m.id === assistantMsgId && !m.model
                    ? { ...m, model: data.model }
                    : m
                ))
              }
              if (!tokenFlushTimeout) {
                tokenFlushTimeout = setTimeout(flushTokens, 50)
              }
              // Flush immediately if buffer is large enough
              if (pendingTokens.length > 20) {
                if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
                flushTokens()
              }
              break
            
            case 'stream_done':
              // LLM streaming finished (workflow may still be running)
              console.log(`✅ Stream done (model: ${data.model})`)
              if (data.model) {
                setMessages(prev => prev.map(m =>
                  m.id === assistantMsgId
                    ? { ...m, model: data.model, provider: data.provider }
                    : m
                ))
              }
              break
            
            case 'content':
              // Append content to the assistant message (fallback/legacy)
              setMessages(prev => prev.map(m =>
                m.id === assistantMsgId
                  ? { ...m, content: m.content + data.content }
                  : m
              ))
              break
            
            case 'download':
              // Add downloadable file to the message
              console.log('📥 Received download event:', data)
              setMessages(prev => prev.map(m =>
                m.id === assistantMsgId
                  ? { 
                      ...m, 
                      downloads: [...(m.downloads || []), {
                        filename: data.filename,
                        content: data.content,
                        preview: data.preview,
                      }]
                    }
                  : m
              ))
              break
            
            case 'progress':
              // Update reasoning steps with progress info
              console.log(`Progress: ${data.completed}/${data.total}`, data.steps)
              if (data.steps) {
                setMessages(prev => prev.map(m =>
                  m.id === assistantMsgId
                    ? { ...m, reasoningSteps: data.steps }
                    : m
                ))
              }
              break
            
            case 'done':
              // Flush any remaining tokens
              if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
              flushTokens()
              setMessages(prev => prev.map(m =>
                m.id === assistantMsgId
                  ? { ...m, status: 'complete', reasoningSteps: undefined }
                  : m
              ))
              clearInactivityTimeout()
              eventSource.close()
              setIsStreaming(false)
              break
            
            case 'error':
              // Flush any remaining tokens
              if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
              flushTokens()
              setMessages(prev => prev.map(m =>
                m.id === assistantMsgId
                  ? { ...m, content: data.content, status: 'error', reasoningSteps: undefined }
                  : m
              ))
              clearInactivityTimeout()
              eventSource.close()
              setIsStreaming(false)
              break
          }
        } catch (e) {
          console.error('Failed to parse SSE data:', e)
        }
      }

      eventSource.onerror = (err) => {
        console.error('SSE error:', err, 'readyState:', eventSource.readyState)
        clearTimeout(sseTimeout)
        clearInactivityTimeout()
        if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
        flushTokens()
        if (!usePolling) {
          // SSE failed, try polling instead
          console.log('SSE connection failed, switching to polling. URL was:', streamUrl)
          eventSource.close()
          pollForResponse(chatId, assistantMsgId)
        }
      }
      
      eventSource.onopen = () => {
        console.log('SSE connection opened successfully')
        resetInactivityTimeout()
      }

    } catch (error) {
      console.error('Stream error:', error)
      if (tokenFlushTimeout) clearTimeout(tokenFlushTimeout)
      flushTokens()
      // Fall back to polling
      pollForResponse(chatId, assistantMsgId)
    }
  }, [])

  // Polling fallback for when SSE doesn't work
  const pollForResponse = useCallback(async (chatId: string, assistantMsgId: string) => {
    const maxAttempts = 60 // 2 minutes max
    let attempts = 0
    
    const poll = async () => {
      try {
        const status = await api.getChatStatus(chatId)

        // Always include downloads if present
        const downloads = status.downloads?.map((d: { filename: string; content: string; preview: string }) => ({
          filename: d.filename,
          content: d.content,
          preview: d.preview,
        })) || []

        // If the workflow finished, finalize even if response is empty/null.
        if (String(status.status).toUpperCase() === 'COMPLETED') {
          setMessages(prev => prev.map(m =>
            m.id === assistantMsgId
              ? { ...m, content: status.response || '', status: 'complete', downloads, reasoningSteps: undefined }
              : m
          ))
          setIsStreaming(false)
          return
        }
        
        if (status.response) {
          setMessages(prev => prev.map(m =>
            m.id === assistantMsgId
              ? { ...m, content: status.response || '', status: 'complete', downloads }
              : m
          ))
          setIsStreaming(false)
          return
        }
        
        if (status.status === 'FAILED') {
          setMessages(prev => prev.map(m =>
            m.id === assistantMsgId
              ? { ...m, content: 'Request failed', status: 'error' }
              : m
          ))
          setIsStreaming(false)
          return
        }
        
        // Still processing, continue polling
        attempts++
        if (attempts < maxAttempts) {
          setTimeout(poll, 2000) // Poll every 2 seconds
        } else {
          setMessages(prev => prev.map(m =>
            m.id === assistantMsgId
              ? { ...m, content: 'Request timed out', status: 'error' }
              : m
          ))
          setIsStreaming(false)
        }
      } catch (error) {
        console.error('Polling error:', error)
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, content: 'Failed to get response', status: 'error' }
            : m
        ))
        setIsStreaming(false)
      }
    }
    
    poll()
  }, [])

  // Handle slash command selection
  const selectSlashCommand = (cmd: typeof slashCommands[0]) => {
    setInput(cmd.cmd + ' ')
    setShowSlashMenu(false)
    inputRef.current?.focus()
  }

  // Handle send
  const handleSend = () => {
    if (!input.trim() || isStreaming) return

    let messageContent = input.trim()
    
    // Process slash commands
    const slashMatch = messageContent.match(/^\/(\w+)\s+(.*)$/s)
    if (slashMatch) {
      const [, cmdName, query] = slashMatch
      const cmd = slashCommands.find(c => c.cmd === '/' + cmdName)
      if (cmd && query.trim()) {
        // Check if this is a discussion command
        if ((cmd as any).isDiscussion) {
          // Set mode if specified
          const mode = (cmd as any).mode || discussionMode
          setDiscussionMode(mode)
          // Trigger discussion with the query
          setInput(query.trim())
          setTimeout(() => handleStartDiscussion(), 0)
          return
        }
        messageContent = cmd.transform(query.trim())
        // Track usage
        if (cmdName === 'search' || cmdName === 'reddit') {
          setUsageStats((prev: typeof usageStats) => ({ ...prev, searches: prev.searches + 1 }))
        } else if (cmdName === 'scrape') {
          setUsageStats((prev: typeof usageStats) => ({ ...prev, scrapes: prev.scrapes + 1 }))
        }
      }
    }
    
    // Track total queries
    setUsageStats((prev: typeof usageStats) => ({ ...prev, queries: prev.queries + 1, chats: prev.chats + 1 }))

    // Capture images BEFORE clearing them
    const imagesToSend = [...pendingImages]
    
    const userMessage: Message = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: messageContent,
      status: 'complete',
      timestamp: new Date(),
      images: imagesToSend.length > 0 ? imagesToSend.map(img => ({
        id: img.id,
        name: img.name,
        preview: img.preview
      })) : undefined,
    }

    setMessages(prev => [...prev, userMessage])
    setInput('')
    setPendingImages([])
    setShowSlashMenu(false)
    
    // Reset textarea height
    if (inputRef.current) {
      inputRef.current.style.height = 'auto'
    }

    sendMessage.mutate({ message: userMessage.content, images: imagesToSend })
  }

  // Handle multi-model discussion
  const handleStartDiscussion = async () => {
    if (!input.trim() || isStreaming) return
    
    const query = input.trim()
    
    // Add user message to chat
    const userMessage: Message = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: `🤝 [Multi-Model Discussion: ${discussionMode}]\n${query}`,
      status: 'complete',
      timestamp: new Date(),
    }
    setMessages(prev => [...prev, userMessage])
    setInput('')
    setIsStreaming(true)
    
    try {
      // Start discussion
      const response = await api.createDiscussion({
        query,
        mode: discussionMode,
        max_turns: 3,
        conversation_history: messages
          .filter(m => m.role !== 'system')
          .slice(-6)
          .map(m => ({ role: m.role, content: m.content })),
      })
      
      setDiscussionId(response.discussion_id)
      setShowDiscussion(true)
      
      // Add placeholder for discussion result
      setMessages(prev => [...prev, {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: '',
        status: 'streaming',
        timestamp: new Date(),
        reasoningSteps: [
          { id: 'discussion', type: 'discussion', status: 'running', label: `🤝 ${response.participating_models.length} models discussing...` }
        ],
      }])
    } catch (error) {
      console.error('Discussion error:', error)
      setIsStreaming(false)
      toast.error('Failed to start discussion')
    }
  }
  
  // Handle discussion completion
  const handleDiscussionComplete = (discussion: Discussion) => {
    setIsStreaming(false)
    setShowDiscussion(false)
    
    // Update the assistant message with final answer
    setMessages(prev => prev.map(m => 
      m.status === 'streaming' && m.reasoningSteps?.some(s => s.type === 'discussion')
        ? {
            ...m,
            content: discussion.final_answer || 'Discussion completed but no answer was generated.',
            status: 'complete',
            reasoningSteps: undefined,
            model: `${discussion.participating_models.map(m => m.name).join(' + ')} (${discussion.mode})`,
          }
        : m
    ))
    
    toast.success(`Discussion completed with ${discussion.turns.length} rounds`)
  }

  // Handle keyboard shortcuts
  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Handle slash menu navigation
    if (showSlashMenu && filteredCommands.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setSelectedSlashIndex(prev => (prev + 1) % filteredCommands.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setSelectedSlashIndex(prev => (prev - 1 + filteredCommands.length) % filteredCommands.length)
        return
      }
      if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) {
        e.preventDefault()
        selectSlashCommand(filteredCommands[selectedSlashIndex])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setShowSlashMenu(false)
        return
      }
    }
    
    // Cmd/Ctrl + Enter to send
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      handleSend()
      return
    }
    // Enter to send (without shift)
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
      return
    }
  }

  // Ref to latest handleNewChat for keyboard shortcut
  const handleNewChatRef = useRef<() => Promise<void>>()

  // Global keyboard shortcuts
  useEffect(() => {
    const handleGlobalKeyDown = (e: KeyboardEvent) => {
      // Cmd/Ctrl + K for new chat
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault()
        handleNewChatRef.current?.()
        return
      }
      // Escape to focus input
      if (e.key === 'Escape' && !isStreaming) {
        inputRef.current?.focus()
        return
      }
    }
    window.addEventListener('keydown', handleGlobalKeyDown)
    return () => window.removeEventListener('keydown', handleGlobalKeyDown)
  }, [isStreaming])

  // Handle suggestion click from welcome screen
  const handleSuggestionClick = (prompt: string) => {
    setInput(prompt)
    // Focus the input and move cursor to end
    setTimeout(() => {
      if (inputRef.current) {
        inputRef.current.focus()
        inputRef.current.selectionStart = inputRef.current.value.length
        inputRef.current.selectionEnd = inputRef.current.value.length
      }
    }, 0)
  }

  // Handle file upload for RAG
  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files || files.length === 0) return

    for (const file of Array.from(files)) {
      const tempId = `file-${Date.now()}-${file.name}`
      const uploadedFile: UploadedFile = {
        id: tempId,
        name: file.name,
        size: file.size,
        status: 'uploading',
      }
      
      setPendingFiles(prev => [...prev, uploadedFile])

      try {
        const formData = new FormData()
        formData.append('files', file)
        
        const response = await fetch('http://localhost:8000/api/v1/rag/upload/files?collection=default', {
          method: 'POST',
          body: formData,
        })

        if (!response.ok) {
          throw new Error('Upload failed')
        }

        const result = await response.json()
        
        setPendingFiles(prev => prev.map(f => 
          f.id === tempId 
            ? { ...f, id: result.documents?.[0]?.doc_id || tempId, status: 'uploaded' as const }
            : f
        ))
        
        // Refresh documents list
        refetchDocs()
        
        // Show success toast
        toast.success(`📄 "${file.name}" uploaded and indexed successfully!`)

      } catch (error) {
        console.error('File upload error:', error)
        setPendingFiles(prev => prev.map(f => 
          f.id === tempId ? { ...f, status: 'error' as const } : f
        ))
        
        toast.error(`Failed to upload "${file.name}". Please try again.`, undefined, {
          label: 'Retry',
          onClick: () => fileInputRef.current?.click()
        })
      }
    }
    
    // Clear the file input
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  // Handle image upload for vision
  const handleImageUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files || files.length === 0) return

    for (const file of Array.from(files)) {
      // Create preview
      const reader = new FileReader()
      reader.onload = async (event) => {
        const preview = event.target?.result as string
        
        try {
          const formData = new FormData()
          formData.append('file', file)
          
          const response = await fetch('http://localhost:8000/api/v1/vision/upload', {
            method: 'POST',
            body: formData,
          })

          if (!response.ok) throw new Error('Image upload failed')

          const result = await response.json()
          
          setPendingImages(prev => [...prev, {
            id: result.id,
            name: result.filename,
            path: result.path,
            preview: preview
          }])
          
        } catch (error) {
          console.error('Image upload error:', error)
          toast.error(`Failed to upload image "${file.name}". Please try again.`)
        }
      }
      reader.readAsDataURL(file)
    }
    
    if (imageInputRef.current) {
      imageInputRef.current.value = ''
    }
  }

  // Delete RAG document
  const handleDeleteDocument = async (docId: string) => {
    try {
      await api.deleteDocument(docId)
      
      refetchDocs()
      setPendingFiles(prev => prev.filter(f => f.id !== docId))
      toast.success('Document removed from knowledge base')
    } catch (error) {
      console.error('Failed to delete document:', error)
      toast.error('Failed to remove document')
    }
  }

  // Save current chat to database
  const saveCurrentChat = async () => {
    if (messages.length === 0) return null
    
    const title = messages[0].content.slice(0, 50) + (messages[0].content.length > 50 ? '...' : '')
    const messagesForDB = messages.map(m => ({
      id: m.id,
      role: m.role,
      content: m.content,
      timestamp: m.timestamp.toISOString(),
      downloads: m.downloads,
    }))
    
    try {
      const response = await api.saveChatSession({
        session_id: currentSessionId || undefined,  // Use session ID
        title,
        messages: messagesForDB,
      })
      
      // Update session ID if new
      if (!currentSessionId && response.id) {
        setCurrentSessionId(response.id)
      }
      
      return response.id
    } catch (e) {
      console.error('Failed to save chat session:', e)
      return null
    }
  }

  // Handle feedback submission
  const [messageFeedback, setMessageFeedback] = useState<Record<string, 'thumbs_up' | 'thumbs_down'>>({})
  
  const handleFeedback = async (messageId: string, feedbackType: 'thumbs_up' | 'thumbs_down') => {
    // Find the message and the user message before it
    const msgIndex = messages.findIndex(m => m.id === messageId)
    const assistantMsg = messages[msgIndex]
    const userMsg = messages.slice(0, msgIndex).reverse().find(m => m.role === 'user')
    
    try {
      await api.submitFeedback({
        message_id: messageId,
        feedback_type: feedbackType,
        session_id: currentSessionId || undefined,
        user_message: userMsg?.content,
        assistant_response: assistantMsg?.content,
      })
      
      // Update local state to show feedback was recorded
      setMessageFeedback(prev => ({ ...prev, [messageId]: feedbackType }))
      toast.success(feedbackType === 'thumbs_up' ? 'Thanks for the feedback! 👍' : 'Thanks for letting us know')
    } catch (e) {
      console.error('Failed to submit feedback:', e)
      toast.error('Failed to submit feedback')
    }
  }

  // Retry failed message
  const handleRetry = useCallback((failedMessage: Message) => {
    // Find the user message before this failed assistant message
    const msgIndex = messages.findIndex(m => m.id === failedMessage.id)
    const userMsg = messages.slice(0, msgIndex).reverse().find(m => m.role === 'user')
    
    if (userMsg) {
      // Remove the failed message
      setMessages(prev => prev.filter(m => m.id !== failedMessage.id))
      
      // Resend the user's original message
      toast.info('Retrying...')
      sendMessage.mutate({ 
        message: userMsg.content, 
        images: userMsg.images?.map(img => ({
          id: img.id,
          name: img.name,
          path: '', // Path might not be available, but we try
          preview: img.preview
        })) || []
      })
    }
  }, [messages, sendMessage, toast])

  // Export current chat as markdown (available via settings)
  const handleExportChat = useCallback(() => {
    if (messages.length === 0) return
    
    const title = messages[0]?.content.slice(0, 50) || 'Chat Export'
    const timestamp = new Date().toISOString().replace(/[:.]/g, '-')
    
    // Build markdown content
    let markdown = `# ${title}\n\n`
    markdown += `*Exported from HelixAI on ${new Date().toLocaleDateString()}*\n\n---\n\n`
    
    for (const msg of messages) {
      if (msg.role === 'user') {
        markdown += `## 👤 You\n\n${msg.content}\n\n`
      } else if (msg.role === 'assistant') {
        markdown += `## 🤖 HelixAI\n\n${msg.content}\n\n`
      }
      markdown += '---\n\n'
    }
    
    // Create and download file
    const blob = new Blob([markdown], { type: 'text/markdown' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `helixai-chat-${timestamp}.md`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }, [messages])

  // Start new chat
  const handleNewChat = async () => {
    if (messages.length > 0) {
      // Save current chat to database
      await saveCurrentChat()
      refetchSessions()
    }
    setMessages([])
    setCurrentChatId(null)
    setCurrentSessionId(null)  // Reset session ID for new chat
    setInput('')
    localStorage.removeItem(STORAGE_KEYS.MESSAGES)
  }
  
  // Update ref for keyboard shortcut
  handleNewChatRef.current = handleNewChat

  // Load a chat from history (ChatSession)
  const handleLoadChat = async (chat: ChatHistory) => {
    console.log('Loading chat session:', chat.id)
    
    // Save current chat first if it has messages and is different
    if (messages.length > 0 && currentSessionId !== chat.id) {
      await saveCurrentChat()
      refetchSessions()
    }
    
    // Load messages from the session (already in chat.messages)
    if (chat.messages && chat.messages.length > 0) {
      setMessages(chat.messages)
      setCurrentSessionId(chat.id)  // Set session ID
      setCurrentChatId(chat.id)     // Also set for UI highlighting
    } else {
      // Fallback: fetch from API if messages not loaded
      try {
        const session = await api.getChatSession(chat.id)
        const loadedMessages = (session.messages || []).map((m: any) => ({
          id: m.id,
          role: m.role as 'user' | 'assistant' | 'system',
          content: m.content,
          timestamp: new Date(m.timestamp),
          status: 'complete' as const,
          downloads: m.downloads,
        }))
        setMessages(loadedMessages)
        setCurrentSessionId(chat.id)  // Set session ID
        setCurrentChatId(chat.id)     // Also set for UI highlighting
      } catch (e) {
        console.error('Failed to load chat session:', e)
      }
    }
  }

  // Toggle dark mode
  const toggleDarkMode = () => {
    const newMode = !isDarkMode
    setIsDarkMode(newMode)
    if (newMode) {
      document.documentElement.classList.add('dark')
      localStorage.setItem('theme', 'dark')
    } else {
      document.documentElement.classList.remove('dark')
      localStorage.setItem('theme', 'light')
    }
  }

  // Filter chat history based on search
  const filteredChatHistory = chatHistory.filter(chat => 
    searchQuery.trim() === '' || 
    chat.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
    chat.lastMessage.toLowerCase().includes(searchQuery.toLowerCase())
  )
  
  // Query client for cache invalidation
  const queryClient = useQueryClient()

  // Delete a chat session from database
  const handleDeleteChat = async (e: React.MouseEvent, chatId: string) => {
    e.stopPropagation() // Prevent triggering loadChat
    
    try {
      // Delete the chat session (not workflow)
      await api.deleteChatSession(chatId)
      
      // If deleting current chat, clear it
      if (currentSessionId === chatId) {
        setMessages([])
        setCurrentChatId(null)
        setCurrentSessionId(null)
        localStorage.removeItem(STORAGE_KEYS.MESSAGES)
      }
      
      // Invalidate the chat sessions query to refresh the list
      queryClient.invalidateQueries({ queryKey: ['chat-sessions'] })
    } catch (e) {
      console.error('Failed to delete chat session:', e)
    }
  }

  return (
    <div className="flex h-full bg-white dark:bg-gray-900">
      {/* Chat History Sidebar - Discord-style */}
      <div className="w-60 bg-gray-100 dark:bg-gray-800 border-r border-gray-200/50 dark:border-gray-800 flex flex-col">
        <div className="p-2 space-y-2">
          <div className="flex gap-1.5">
            <button
              onClick={handleNewChat}
              className="flex-1 px-2.5 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-md text-xs font-medium flex items-center justify-center gap-1.5 transition-colors"
            >
              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
              </svg>
              New Chat
            </button>
            <button
              onClick={() => setShowSettings(true)}
              className="p-1.5 bg-gray-200 dark:bg-gray-700 hover:bg-gray-300 dark:hover:bg-gray-600 rounded-md transition-colors"
              title="Settings"
            >
              <svg className="w-4 h-4 text-gray-600 dark:text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
              </svg>
            </button>
          </div>
          
          {/* Search chats */}
          <div className="relative">
            <svg className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search..."
              className="w-full pl-8 pr-2 py-1.5 text-xs bg-gray-200/50 dark:bg-gray-700/50 border-0 rounded-md focus:outline-none focus:ring-1 focus:ring-indigo-500/50 text-gray-700 dark:text-gray-300 placeholder-gray-400"
            />
          </div>
        </div>
        
        <div className="flex-1 overflow-y-auto px-1.5">
          {/* Loading skeleton */}
          {isLoadingSessions && (
            <div className="space-y-1">
              {[1, 2, 3].map(i => (
                <div key={i} className="px-2 py-1.5">
                  <div className="h-3 bg-gray-200 dark:bg-gray-700 rounded animate-pulse" />
                </div>
              ))}
            </div>
          )}
          
          {!isLoadingSessions && filteredChatHistory.map(chat => (
            <div
              key={chat.id}
              onClick={() => handleLoadChat(chat)}
              className={`w-full text-left px-2 py-1.5 rounded-md mb-0.5 group cursor-pointer transition-colors ${
                currentChatId === chat.id
                  ? 'bg-indigo-100 dark:bg-indigo-900/40'
                  : 'hover:bg-gray-200/70 dark:hover:bg-gray-700/50'
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <div className="flex-1 min-w-0">
                  <div className={`text-xs truncate ${
                    currentChatId === chat.id
                      ? 'text-indigo-700 dark:text-indigo-300 font-medium'
                      : 'text-gray-700 dark:text-gray-300'
                  }`}>
                    {chat.title}
                  </div>
                </div>
                <button
                  onClick={(e) => handleDeleteChat(e, chat.id)}
                  className="p-1 rounded opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500 transition-opacity"
                  title="Delete"
                >
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>
            </div>
          ))}
          
          {!isLoadingSessions && filteredChatHistory.length === 0 && (
            <div className="text-center py-8">
              <p className="text-gray-400 dark:text-gray-500 text-sm">
                {searchQuery ? 'No matching chats' : 'No conversations yet'}
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Settings Modal */}
      {showSettings && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50" onClick={() => setShowSettings(false)}>
          <div className="bg-white dark:bg-gray-800 rounded-xl shadow-xl w-full max-w-md m-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-gray-700">
              <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">Settings</h2>
              <button
                onClick={() => setShowSettings(false)}
                className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700 text-gray-500"
              >
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
            <div className="p-4 space-y-4">
              {/* Theme Toggle */}
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-medium text-gray-800 dark:text-gray-200 text-sm">Dark Mode</div>
                  <div className="text-xs text-gray-500 dark:text-gray-400">Toggle theme</div>
                </div>
                <button
                  onClick={toggleDarkMode}
                  className={`relative w-10 h-5 rounded-full transition-colors ${isDarkMode ? 'bg-indigo-600' : 'bg-gray-300'}`}
                >
                  <div className={`absolute top-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${isDarkMode ? 'translate-x-5' : 'translate-x-0.5'}`} />
                </button>
              </div>
              
              {/* Export Chat */}
              {messages.length > 0 && (
                <div className="flex items-center justify-between">
                  <div>
                    <div className="font-medium text-gray-800 dark:text-gray-200 text-sm">Export Chat</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">Download as Markdown</div>
                  </div>
                  <button
                    onClick={handleExportChat}
                    className="px-3 py-1.5 text-xs bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 rounded-md transition-colors"
                  >
                    Export
                  </button>
                </div>
              )}
              
              {/* Keyboard Shortcuts */}
              <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                <div className="font-medium text-gray-800 dark:text-gray-200 text-sm mb-2">Shortcuts</div>
                <div className="space-y-1.5 text-xs">
                  <div className="flex justify-between text-gray-600 dark:text-gray-400">
                    <span>Send</span>
                    <span className="text-gray-400"><kbd className="px-1 py-0.5 bg-gray-100 dark:bg-gray-700 rounded text-[10px]">Enter</kbd></span>
                  </div>
                  <div className="flex justify-between text-gray-600 dark:text-gray-400">
                    <span>New chat</span>
                    <span><kbd className="px-1 py-0.5 bg-gray-100 dark:bg-gray-700 rounded text-[10px]">⌘K</kbd></span>
                  </div>
                </div>
              </div>
              
              {/* Slash Commands */}
              <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                <div className="font-medium text-gray-800 dark:text-gray-200 text-sm mb-2">Commands</div>
                <div className="grid grid-cols-2 gap-1.5 text-xs">
                  {slashCommands.map(cmd => {
                    const isDisabled = offlineStatus?.offline_mode && cmd.requiresOnline
                    return (
                      <div 
                        key={cmd.cmd} 
                        className={`flex items-center gap-2 ${isDisabled ? 'text-gray-400 dark:text-gray-600 opacity-50' : 'text-gray-600 dark:text-gray-400'}`}
                        title={isDisabled ? 'Unavailable in offline mode' : cmd.description}
                      >
                        <span>{cmd.icon}</span>
                        <code className={isDisabled ? 'text-gray-400 dark:text-gray-600' : 'text-indigo-600 dark:text-indigo-400'}>{cmd.cmd}</code>
                        {isDisabled && <span className="text-xs text-amber-500">⚡</span>}
                      </div>
                    )
                  })}
                </div>
              </div>
              
              {/* Usage Stats */}
              <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                <div className="font-medium text-gray-800 dark:text-gray-200 mb-2">📊 Usage Stats</div>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-2 text-center">
                    <div className="text-2xl font-bold text-indigo-600 dark:text-indigo-400">{usageStats.queries}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">Total Queries</div>
                  </div>
                  <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-2 text-center">
                    <div className="text-2xl font-bold text-green-600 dark:text-green-400">{usageStats.searches}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">Web Searches</div>
                  </div>
                  <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-2 text-center">
                    <div className="text-2xl font-bold text-orange-600 dark:text-orange-400">{usageStats.scrapes}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">Pages Scraped</div>
                  </div>
                  <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-2 text-center">
                    <div className="text-2xl font-bold text-purple-600 dark:text-purple-400">{usageStats.chats}</div>
                    <div className="text-xs text-gray-500 dark:text-gray-400">Chat Messages</div>
                  </div>
                </div>
              </div>
              
              {/* About */}
              <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                <div className="text-sm text-gray-500 dark:text-gray-400">
                  <strong>HelixAI</strong> - Local AI Assistant
                  <br />
                  Running on Ollama with llama3
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Main Chat Area */}
      <div className="flex-1 flex flex-col">
        {/* Messages Area */}
        <div className="flex-1 overflow-y-auto">
          {messages.length === 0 ? (
            <WelcomeScreen onSuggestionClick={handleSuggestionClick} />
          ) : (
            <div className="max-w-4xl mx-auto py-8 px-6">
              {messages.map(message => (
                <MessageBubble 
                  key={message.id} 
                  message={message} 
                  feedback={messageFeedback[message.id]}
                  onFeedback={handleFeedback}
                  onRetry={handleRetry}
                  toast={toast}
                />
              ))}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Input Area - Modern WhatsApp-style */}
        <div className="border-t border-[#313244]/60 p-6 bg-gradient-to-b from-[#1e1e2e]/80 to-[#181825]/90 backdrop-blur-xl">
          {/* Offline mode notice */}
          {offlineStatus?.offline_mode && (
            <div className="max-w-3xl mx-auto mb-3">
              <div className="flex items-center gap-2.5 px-3 py-2 bg-amber-500/10 border border-amber-500/30 rounded-xl text-xs text-amber-300 backdrop-blur-sm">
                <div className="w-2 h-2 rounded-full bg-amber-400 flex-shrink-0 shadow-[0_0_8px_rgba(251,191,36,0.6)] animate-pulse" />
                <span className="font-medium">Offline mode — Web tools unavailable</span>
              </div>
            </div>
          )}
          
          {/* Documents panel (collapsible) */}
          {showDocuments && ragDocuments?.documents && ragDocuments.documents.length > 0 && (
            <div className="max-w-3xl mx-auto mb-3 p-2.5 bg-white dark:bg-gray-800 rounded-lg border border-gray-200/50 dark:border-gray-700/50">
              <div className="flex items-center justify-between mb-2">
                <h4 className="text-xs font-medium text-gray-600 dark:text-gray-400">📚 Knowledge Base</h4>
                <button 
                  onClick={() => setShowDocuments(false)}
                  className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 transition-colors"
                >
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>
              <div className="space-y-2 max-h-32 overflow-y-auto">
                {ragDocuments.documents.map((doc: RAGDocument) => (
                  <div key={doc.id} className="flex items-center justify-between text-xs bg-white dark:bg-gray-700 p-2 rounded-lg shadow-sm">
                    <span className="text-gray-600 dark:text-gray-300 truncate flex-1">{doc.filename}</span>
                    <span className="text-gray-400 mx-2">{doc.chunk_count} chunks</span>
                    <button
                      onClick={() => handleDeleteDocument(doc.id)}
                      className="text-red-400 hover:text-red-600 p-1 transition-colors"
                      title="Remove document"
                    >
                      <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                      </svg>
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Pending uploads indicator */}
          {pendingFiles.filter(f => f.status === 'uploading').length > 0 && (
            <div className="max-w-3xl mx-auto mb-3">
              <div className="flex items-center gap-2 text-sm text-indigo-600 dark:text-indigo-400">
                <svg className="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                </svg>
                Uploading {pendingFiles.filter(f => f.status === 'uploading').length} file(s)...
              </div>
            </div>
          )}

          <div className="max-w-3xl mx-auto relative">
            {/* Hidden file input */}
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              accept=".txt,.md,.pdf,.json,.csv,.py,.js,.ts,.html,.css"
              multiple
              className="hidden"
            />
            
            {/* Hidden image input */}
            <input
              type="file"
              ref={imageInputRef}
              onChange={handleImageUpload}
              accept="image/*"
              multiple
              className="hidden"
            />

            {/* Slash command menu */}
            {showSlashMenu && filteredCommands.length > 0 && (
              <div className="absolute bottom-full left-0 w-full mb-1.5 bg-white dark:bg-gray-800 rounded-lg shadow-lg border border-gray-200 dark:border-gray-700 overflow-hidden z-10">
                <div className="px-3 py-1.5 text-[11px] text-gray-500 dark:text-gray-400 border-b border-gray-100 dark:border-gray-700/50 bg-gray-50 dark:bg-gray-800/50">
                  Commands — ↑↓ navigate, Tab select
                  {offlineStatus?.offline_mode && <span className="ml-2 text-amber-500">(Some unavailable offline)</span>}
                </div>
                <div className="max-h-48 overflow-y-auto">
                  {filteredCommands.map((cmd, idx) => {
                    const isDisabled = offlineStatus?.offline_mode && cmd.requiresOnline
                    return (
                      <button
                        key={cmd.cmd}
                        onClick={() => !isDisabled && selectSlashCommand(cmd)}
                        disabled={isDisabled}
                        className={`w-full px-3 py-1.5 flex items-center gap-2.5 text-left transition-colors text-sm ${
                          isDisabled 
                            ? 'opacity-40 cursor-not-allowed'
                            : idx === selectedSlashIndex 
                              ? 'bg-indigo-50 dark:bg-indigo-900/30' 
                              : 'hover:bg-gray-50 dark:hover:bg-gray-700/50'
                        }`}
                      >
                        <span className="text-xl">{cmd.icon}</span>
                        <div className="flex-1">
                          <div className="font-medium text-gray-800 dark:text-gray-200">{cmd.cmd}</div>
                          <div className="text-xs text-gray-500 dark:text-gray-400">{cmd.description}</div>
                        </div>
                        {isDisabled && (
                          <span className="text-xs text-amber-500 bg-amber-100 dark:bg-amber-900/30 px-2 py-0.5 rounded">Offline</span>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Image previews - Enhanced vision upload area */}
            {pendingImages.length > 0 && (
              <div className="mb-3 p-3 bg-gradient-to-r from-purple-500/10 to-indigo-500/10 border border-purple-500/20 rounded-xl">
                <div className="flex items-center gap-2 mb-2 text-sm text-purple-300">
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                  </svg>
                  <span className="font-medium">Vision Analysis</span>
                  <span className="text-purple-400/70">• {pendingImages.length} image{pendingImages.length > 1 ? 's' : ''} ready</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {pendingImages.map((img) => (
                    <div key={img.id} className="relative group/img">
                      <img 
                        src={img.preview} 
                        alt={img.name}
                        className="w-20 h-20 object-cover rounded-lg border-2 border-purple-500/30 shadow-lg shadow-purple-500/10 transition-all duration-200 group-hover/img:scale-105 group-hover/img:border-purple-400/50"
                      />
                      <button
                        onClick={() => setPendingImages(prev => prev.filter(i => i.id !== img.id))}
                        className="absolute -top-1.5 -right-1.5 w-5 h-5 bg-red-500 hover:bg-red-600 text-white rounded-full opacity-0 group-hover/img:opacity-100 transition-all duration-200 text-xs flex items-center justify-center shadow-lg"
                        title="Remove image"
                      >
                        ×
                      </button>
                      <div className="absolute inset-0 rounded-lg bg-gradient-to-t from-black/60 to-transparent opacity-0 group-hover/img:opacity-100 transition-opacity flex items-end justify-center pb-1">
                        <span className="text-[9px] text-white/90 font-medium px-1 truncate max-w-[72px]">
                          {img.name}
                        </span>
                      </div>
                    </div>
                  ))}
                  {/* Add more images button */}
                  <button
                    onClick={() => imageInputRef.current?.click()}
                    className="w-20 h-20 rounded-lg border-2 border-dashed border-purple-500/30 hover:border-purple-400/50 bg-purple-500/5 hover:bg-purple-500/10 flex flex-col items-center justify-center gap-1 transition-all duration-200 text-purple-400/70 hover:text-purple-300"
                    title="Add more images"
                  >
                    <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                    </svg>
                    <span className="text-[10px]">Add</span>
                  </button>
                </div>
              </div>
            )}

            <textarea
              ref={inputRef}
              value={input}
              onChange={handleInputChange}
              onKeyDown={handleKeyDown}
              placeholder="Message HelixAI... (type / for commands)"
              disabled={isStreaming}
              rows={1}
              className="w-full px-5 py-4 pr-32 border-0 rounded-2xl resize-none focus:outline-none focus:ring-2 focus:ring-indigo-500/40 bg-[#2a2a3e]/60 backdrop-blur-sm border border-[#3a3a4e]/50 text-slate-100 placeholder-slate-500 disabled:opacity-50 text-base leading-relaxed transition-all duration-200 shadow-lg focus:shadow-xl"
              style={{ minHeight: '56px', maxHeight: '160px' }}
            />

            {/* Action buttons - Modern floating style */}
            <div className="absolute right-2.5 bottom-2.5 flex items-center gap-1.5">
              {/* Documents indicator/toggle */}
              {ragDocuments?.documents && ragDocuments.documents.length > 0 && (
                <button
                  onClick={() => setShowDocuments(!showDocuments)}
                  className={`p-2 rounded-xl transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5 ${
                    showDocuments 
                      ? 'bg-indigo-500/25 border border-indigo-500/40 text-indigo-300' 
                      : 'bg-[#2a2a3e]/80 border border-[#3a3a4e]/60 hover:bg-[#3a3a4e] text-slate-400 hover:text-slate-200'
                  }`}
                  title={`${ragDocuments.documents.length} document(s) in knowledge base`}
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" />
                  </svg>
                </button>
              )}

              {/* Image upload button - Vision */}
              <button
                onClick={() => imageInputRef.current?.click()}
                disabled={isStreaming}
                className={`p-2 rounded-xl transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5 disabled:opacity-40 disabled:cursor-not-allowed ${
                  pendingImages.length > 0
                    ? 'bg-purple-500/25 border border-purple-500/40 text-purple-300 hover:bg-purple-500/35'
                    : 'bg-[#2a2a3e]/80 border border-[#3a3a4e]/60 hover:bg-purple-500/15 hover:border-purple-500/30 text-slate-400 hover:text-purple-300'
                }`}
                title="Upload images for vision analysis (AI can see and analyze images)"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                </svg>
              </button>

              {/* File upload button - RAG */}
              <button
                onClick={() => fileInputRef.current?.click()}
                disabled={isStreaming}
                className="p-2 rounded-xl bg-[#2a2a3e]/80 border border-[#3a3a4e]/60 hover:bg-[#3a3a4e] text-slate-400 hover:text-slate-200 disabled:opacity-40 disabled:cursor-not-allowed transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5"
                title="Upload documents for knowledge base (RAG)"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13" />
                </svg>
              </button>

              {/* Voice input button - Speech to Text */}
              <VoiceInput
                onTranscription={(text) => {
                  setInput(prev => prev ? `${prev} ${text}` : text)
                  inputRef.current?.focus()
                }}
                disabled={isStreaming}
                className="shadow-lg"
              />

              {/* Send button - Gradient, prominent */}
              <button
                onClick={handleSend}
                disabled={(!input.trim() && pendingImages.length === 0) || isStreaming}
                className="p-2 rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600 hover:from-indigo-600 hover:to-purple-700 disabled:from-slate-700 disabled:to-slate-800 disabled:cursor-not-allowed text-white transition-all duration-200 shadow-lg hover:shadow-xl disabled:shadow-none hover:-translate-y-0.5 disabled:translate-y-0"
              >
                {isStreaming ? (
                  <svg className="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                  </svg>
                ) : (
                  <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                    <path d="M10.894 2.553a1 1 0 00-1.788 0l-7 14a1 1 0 001.169 1.409l5-1.429A1 1 0 009 15.571V11a1 1 0 112 0v4.571a1 1 0 00.725.962l5 1.428a1 1 0 001.17-1.408l-7-14z" />
                  </svg>
                )}
              </button>
            </div>
          </div>
          <p className="text-center text-[11px] text-slate-500 mt-2.5 font-medium">
            HelixAI • 100% Local • Privacy First
          </p>
        </div>
      </div>
      
      {/* Multi-model Discussion Panel - Slide-over */}
      {showDiscussion && discussionId && (
        <div className="fixed inset-0 z-50 flex">
          {/* Backdrop */}
          <div 
            className="absolute inset-0 bg-black/50 backdrop-blur-sm"
            onClick={() => setShowDiscussion(false)}
          />
          
          {/* Panel */}
          <div className="relative ml-auto w-full max-w-2xl h-full bg-[#1a1a2e] shadow-2xl animate-in slide-in-from-right duration-300">
            <DiscussionPanel
              discussionId={discussionId}
              onComplete={handleDiscussionComplete}
              onClose={() => {
                setShowDiscussion(false)
                setIsStreaming(false)
              }}
            />
          </div>
        </div>
      )}
    </div>
  )
}

// Welcome Screen Component - Simple greeting like Claude
function WelcomeScreen({ onSuggestionClick }: { onSuggestionClick: (text: string) => void }) {
  const [currentTime, setCurrentTime] = useState(new Date())
  
  useEffect(() => {
    // Update immediately and then every minute
    const updateTime = () => setCurrentTime(new Date())
    updateTime()
    const timer = setInterval(updateTime, 60000)
    return () => clearInterval(timer)
  }, [])
  
  const getGreeting = () => {
    const hour = currentTime.getHours()
    if (hour < 12) return 'Good morning'
    if (hour < 17) return 'Good afternoon'
    return 'Good evening'
  }
  
  const formatDate = () => {
    return currentTime.toLocaleDateString(undefined, { 
      weekday: 'long', 
      month: 'long', 
      day: 'numeric' 
    })
  }
  
  const formatClock = () => {
    return currentTime.toLocaleTimeString(undefined, { 
      hour: '2-digit', 
      minute: '2-digit',
      hour12: true 
    })
  }

  // Shortcut categories with tools
  const shortcutCategories = [
    {
      title: 'Research & Web',
      icon: '🌐',
      items: [
        { label: 'Search the web', icon: '🔍', prompt: 'Search the web for ' },
        { label: 'Search Reddit', icon: '🔸', prompt: 'Search Reddit for ' },
        { label: 'Scrape website', icon: '📄', prompt: 'Scrape this URL: ' },
      ]
    },
    {
      title: 'Code & Execute',
      icon: '💻',
      items: [
        { label: 'Write code', icon: '✍️', prompt: 'Write code for ' },
        { label: 'Run Python', icon: '▶️', prompt: 'Run this Python code: ' },
        { label: 'Shell command', icon: '🖥️', prompt: 'Run shell command: ' },
      ]
    },
    {
      title: 'Files',
      icon: '📁',
      items: [
        { label: 'List files', icon: '📂', prompt: 'List files in ' },
        { label: 'Read file', icon: '📖', prompt: 'Read the file ' },
        { label: 'Write file', icon: '✏️', prompt: 'Write to file ' },
      ]
    },
    {
      title: 'Analysis',
      icon: '🧠',
      items: [
        { label: 'Explain', icon: '💡', prompt: 'Explain ' },
        { label: 'Summarize', icon: '📝', prompt: 'Summarize ' },
        { label: 'Analyze', icon: '🔬', prompt: 'Analyze ' },
      ]
    },
    {
      title: 'Multi-Model Discussion',
      icon: '🤝',
      items: [
        { label: 'Consensus', icon: '🤝', prompt: '/consensus ' },
        { label: 'Debate', icon: '⚔️', prompt: '/debate ' },
        { label: 'Review', icon: '📝', prompt: '/review ' },
        { label: 'Round Robin', icon: '🔄', prompt: '/round_robin ' },
        { label: 'Expert Panel', icon: '👥', prompt: '/panel ' },
      ]
    },
  ]

  return (
    <div className="h-full flex flex-col items-center justify-center px-4 overflow-y-auto py-8">
      {/* Time display */}
      <div className="text-center mb-6">
        <div className="text-5xl font-light text-gray-800 dark:text-gray-100 mb-2">
          {formatClock()}
        </div>
        <div className="text-lg text-gray-500 dark:text-gray-400">
          {formatDate()}
        </div>
      </div>
      
      {/* Greeting */}
      <h1 className="text-3xl font-medium text-gray-800 dark:text-gray-100 mb-2">
        {getGreeting()}
      </h1>
      <p className="text-lg text-gray-500 dark:text-gray-400 mb-8">
        How can I help you today?
      </p>
      
      {/* Tool categories grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 max-w-4xl w-full px-4">
        {shortcutCategories.map((category) => (
          <div 
            key={category.title}
            className="bg-gray-50 dark:bg-gray-800/50 rounded-xl p-4 border border-gray-200 dark:border-gray-700"
          >
            <div className="flex items-center gap-2 mb-3">
              <span className="text-lg">{category.icon}</span>
              <span className="text-sm font-medium text-gray-700 dark:text-gray-300">{category.title}</span>
            </div>
            <div className="flex flex-col gap-2">
              {category.items.map((item) => (
                <button
                  key={item.label}
                  onClick={() => onSuggestionClick(item.prompt)}
                  className="flex items-center gap-2 px-3 py-2 text-sm text-gray-600 dark:text-gray-400 bg-white dark:bg-gray-700/50 hover:bg-gray-100 dark:hover:bg-gray-600/50 border border-gray-200 dark:border-gray-600 rounded-lg transition-all hover:scale-[1.02] cursor-pointer text-left"
                >
                  <span>{item.icon}</span>
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Slash command hint */}
      <div className="mt-6 text-sm text-gray-400 dark:text-gray-500">
        <span>💡 Tip: Type <kbd className="px-1.5 py-0.5 bg-gray-100 dark:bg-gray-800 rounded text-xs font-mono">/</kbd> in the chat to see all commands</span>
      </div>
      
      {/* Keyboard shortcut hints */}
      <div className="mt-4 flex gap-6 text-xs text-gray-400 dark:text-gray-500">
        <span><kbd className="px-1.5 py-0.5 bg-gray-100 dark:bg-gray-800 rounded text-[10px]">⌘</kbd> + <kbd className="px-1.5 py-0.5 bg-gray-100 dark:bg-gray-800 rounded text-[10px]">Enter</kbd> to send</span>
        <span><kbd className="px-1.5 py-0.5 bg-gray-100 dark:bg-gray-800 rounded text-[10px]">⌘</kbd> + <kbd className="px-1.5 py-0.5 bg-gray-100 dark:bg-gray-800 rounded text-[10px]">K</kbd> new chat</span>
      </div>
    </div>
  )
}

// Message Bubble Component - Clean, minimal design
function MessageBubble({ 
  message, 
  feedback, 
  onFeedback,
  onRetry,
  toast,
}: { 
  message: Message
  feedback?: 'thumbs_up' | 'thumbs_down'
  onFeedback?: (messageId: string, type: 'thumbs_up' | 'thumbs_down') => void
  onRetry?: (message: Message) => void
  toast: ReturnType<typeof useToast>
}) {
  const isUser = message.role === 'user'
  const isSystem = message.role === 'system'
  const isError = message.status === 'error'
  const isStreaming = message.status === 'streaming'
  const hasReasoningSteps = message.reasoningSteps && message.reasoningSteps.length > 0
  const [copied, setCopied] = useState(false)
  const [isTTSPlaying, setIsTTSPlaying] = useState(false)
  const [isGeneratingTTS, setIsGeneratingTTS] = useState(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)

  const handleCopy = async () => {
    if (!message.content) return
    try {
      await navigator.clipboard.writeText(message.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy:', err)
    }
  }

  // System messages (file uploads, etc)
  if (isSystem) {
    return (
      <div className="flex justify-center mb-4">
        <div className={`px-4 py-2 rounded-lg text-sm ${
          isError 
            ? 'bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400'
            : 'bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-400'
        }`}>
          {message.content}
        </div>
      </div>
    )
  }

  return (
    <div className={`flex gap-4 mb-8 group message-bubble ${isUser ? 'flex-row-reverse' : ''}`}>
      {/* Avatar - Discord/WhatsApp style */}
      <div className="flex flex-col items-center flex-shrink-0">
        <div className={`w-10 h-10 rounded-full flex items-center justify-center text-base font-bold shadow-lg transition-all duration-200 group-hover:scale-105 ${
          isUser 
            ? 'bg-gradient-to-br from-indigo-500 to-purple-600 text-white shadow-indigo-500/30' 
            : 'bg-gradient-to-br from-emerald-400 to-teal-500 text-white shadow-emerald-500/30'
        }`}>
          {isUser ? '👤' : '🤖'}
        </div>
        {/* Model name badge - only for assistant messages */}
        {!isUser && message.model && (
          <span className="mt-1.5 px-2 py-0.5 text-[10px] font-bold bg-gradient-to-r from-purple-500/15 to-indigo-500/15 border border-purple-500/20 text-purple-400 rounded-full truncate max-w-[70px] shadow-sm" title={`${message.model} (${message.provider || 'unknown'})`}>
            {message.model}
          </span>
        )}
      </div>

      {/* Content */}
      <div className={`flex-1 max-w-[75%] ${isUser ? 'text-right' : ''}`}>
        {/* Reasoning Steps - Show while processing */}
        {hasReasoningSteps && !message.content && (
          <ReasoningSteps steps={message.reasoningSteps!} />
        )}
        
        {/* Image attachments for user messages */}
        {isUser && message.images && message.images.length > 0 && (
          <div className={`flex flex-wrap gap-2 mb-2 ${isUser ? 'justify-end' : 'justify-start'}`}>
            {message.images.map((img) => (
              <div key={img.id} className="relative group/img">
                <img 
                  src={img.preview} 
                  alt={img.name}
                  className="w-24 h-24 object-cover rounded-xl border-2 border-indigo-500/30 shadow-lg transition-transform duration-200 hover:scale-105 cursor-pointer"
                  onClick={() => window.open(img.preview, '_blank')}
                />
                <div className="absolute inset-0 rounded-xl bg-gradient-to-t from-black/50 to-transparent opacity-0 group-hover/img:opacity-100 transition-opacity flex items-end justify-center pb-2">
                  <span className="text-[10px] text-white/90 font-medium px-2 truncate max-w-[90px]">
                    {img.name}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
        
        <div className="relative inline-block">
          <div className={`rounded-2xl px-5 py-4 selectable shadow-lg transition-all duration-200 group-hover:shadow-xl ${
            isUser 
              ? 'bg-gradient-to-br from-indigo-500 to-indigo-600 text-white shadow-indigo-500/20' 
              : isError
                ? 'bg-gradient-to-br from-red-500/10 to-red-600/10 border border-red-500/30 text-red-300 shadow-red-500/10'
                : 'bg-[#2a2a3e]/80 backdrop-blur-sm border border-[#3a3a4e]/50 text-slate-100 shadow-black/20'
          }`}>
            {/* Vision indicator badge for messages with images */}
            {isUser && message.images && message.images.length > 0 && (
              <div className="flex items-center gap-1.5 text-indigo-200/80 text-xs mb-2 pb-2 border-b border-white/10">
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                </svg>
                <span>Vision Analysis • {message.images.length} image{message.images.length > 1 ? 's' : ''}</span>
              </div>
            )}
            
            <div className="text-base leading-relaxed">
              {message.content ? (
                isUser ? (
                  <span className="whitespace-pre-wrap">{message.content}</span>
                ) : (
                  <MarkdownRenderer content={message.content} />
                )
              ) : (
                isStreaming && !hasReasoningSteps && <StreamingIndicator model={message.model} />
              )}
            </div>
            
            {/* Downloadable files */}
            {message.downloads && message.downloads.length > 0 && (
              <div className="mt-3 pt-3 border-t border-white/10">
                {message.downloads.map((file, idx) => (
                  <DownloadButton key={idx} file={file} />
                ))}
              </div>
            )}
            
            {/* Error retry button */}
            {isError && onRetry && (
              <div className="mt-3 pt-3 border-t border-red-500/20">
                <button
                  onClick={() => onRetry(message)}
                  className="flex items-center gap-2 px-3 py-1.5 text-sm bg-red-500/20 hover:bg-red-500/30 border border-red-500/30 rounded-lg text-red-300 hover:text-red-200 transition-colors"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                  </svg>
                  Retry
                </button>
              </div>
            )}
          </div>
          
          {/* Action buttons - WhatsApp-style, appear on hover */}
          {message.content && !isStreaming && !isUser && (
            <div className={`absolute -bottom-2 ${isUser ? 'left-0 -translate-x-full mr-2' : 'right-0 translate-x-full ml-2'} flex items-center gap-1.5 opacity-0 group-hover:opacity-100 transition-all duration-200`}>
              {/* Copy button */}
              <button
                onClick={handleCopy}
                className="p-2 rounded-xl bg-[#2a2a3e]/90 backdrop-blur-sm border border-[#3a3a4e]/70 hover:bg-[#3a3a4e] text-slate-300 hover:text-white shadow-lg hover:shadow-xl transition-all duration-200 hover:-translate-y-0.5"
                title="Copy to clipboard"
              >
                {copied ? (
                  <svg className="w-3.5 h-3.5 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" />
                  </svg>
                ) : (
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
                  </svg>
                )}
              </button>

              {/* TTS button - toggles between play and stop */}
              <button
                onClick={async () => {
                  // If playing, stop it
                  if (isTTSPlaying && audioRef.current) {
                    audioRef.current.pause()
                    audioRef.current.currentTime = 0
                    setIsTTSPlaying(false)
                    toast.info('Audio stopped')
                    return
                  }
                  
                  // If already generating, ignore
                  if (isGeneratingTTS) return
                  
                  try {
                    setIsGeneratingTTS(true)
                    toast.info('Generating audio...')
                    
                    // Strip markdown for cleaner speech
                    const cleanText = message.content
                      .replace(/```[\s\S]*?```/g, 'code block')  // Replace code blocks
                      .replace(/`([^`]+)`/g, '$1')  // Remove inline code backticks
                      .replace(/\*\*([^*]+)\*\*/g, '$1')  // Remove bold
                      .replace(/\*([^*]+)\*/g, '$1')  // Remove italic
                      .replace(/#+\s/g, '')  // Remove headers
                      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')  // Links to text
                      .replace(/[-*]\s/g, '')  // Remove list markers
                      .trim()
                    
                    // Use backend TTS API
                    const response = await api.synthesizeSpeech(cleanText)
                    
                    // Convert base64 to audio and play
                    const audioData = atob(response.audio_base64)
                    const audioArray = new Uint8Array(audioData.length)
                    for (let i = 0; i < audioData.length; i++) {
                      audioArray[i] = audioData.charCodeAt(i)
                    }
                    const audioBlob = new Blob([audioArray], { type: `audio/${response.format}` })
                    const audioUrl = URL.createObjectURL(audioBlob)
                    
                    const audio = new Audio(audioUrl)
                    audioRef.current = audio
                    
                    audio.onended = () => {
                      URL.revokeObjectURL(audioUrl)
                      setIsTTSPlaying(false)
                      audioRef.current = null
                    }
                    audio.onerror = () => {
                      toast.error('Failed to play audio')
                      URL.revokeObjectURL(audioUrl)
                      setIsTTSPlaying(false)
                      audioRef.current = null
                    }
                    
                    await audio.play()
                    setIsTTSPlaying(true)
                    setIsGeneratingTTS(false)
                  } catch (error) {
                    console.error('TTS error:', error)
                    toast.error('Failed to generate speech')
                    setIsGeneratingTTS(false)
                  }
                }}
                disabled={isGeneratingTTS}
                className={`p-2 rounded-xl backdrop-blur-sm border shadow-lg hover:shadow-xl transition-all duration-200 hover:-translate-y-0.5 ${
                  isTTSPlaying
                    ? 'bg-red-500/20 border-red-500/40 text-red-300'
                    : isGeneratingTTS
                    ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                    : 'bg-[#2a2a3e]/90 border-[#3a3a4e]/70 hover:bg-[#3a3a4e] text-slate-300 hover:text-white'
                }`}
                title={isTTSPlaying ? 'Stop audio' : isGeneratingTTS ? 'Generating...' : 'Listen to message'}
              >
                {isTTSPlaying ? (
                  /* Stop icon */
                  <svg className="w-3.5 h-3.5" fill="currentColor" viewBox="0 0 24 24">
                    <rect x="6" y="6" width="12" height="12" rx="1" />
                  </svg>
                ) : isGeneratingTTS ? (
                  /* Loading spinner */
                  <svg className="w-3.5 h-3.5 animate-spin" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                  </svg>
                ) : (
                  /* Speaker icon */
                  <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15.536 8.464a5 5 0 010 7.072m2.828-9.9a9 9 0 010 12.728M5.586 15H4a1 1 0 01-1-1v-4a1 1 0 011-1h1.586l4.707-4.707C10.923 3.663 12 4.109 12 5v14c0 .891-1.077 1.337-1.707.707L5.586 15z" />
                  </svg>
                )}
              </button>
              
              {/* Thumbs up */}
              <button
                onClick={() => onFeedback?.(message.id, 'thumbs_up')}
                className={`p-2 rounded-xl backdrop-blur-sm border shadow-lg hover:shadow-xl transition-all duration-200 hover:-translate-y-0.5 ${
                  feedback === 'thumbs_up'
                    ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300'
                    : 'bg-[#2a2a3e]/90 border-[#3a3a4e]/70 hover:bg-emerald-500/10 text-slate-400 hover:text-emerald-300'
                }`}
                title="Good response"
              >
                <svg className="w-3.5 h-3.5" fill={feedback === 'thumbs_up' ? 'currentColor' : 'none'} stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14 10h4.764a2 2 0 011.789 2.894l-3.5 7A2 2 0 0115.263 21h-4.017c-.163 0-.326-.02-.485-.06L7 20m7-10V5a2 2 0 00-2-2h-.095c-.5 0-.905.405-.905.905 0 .714-.211 1.412-.608 2.006L7 11v9m7-10h-2M7 20H5a2 2 0 01-2-2v-6a2 2 0 012-2h2.5" />
                </svg>
              </button>
              
              {/* Thumbs down */}
              <button
                onClick={() => onFeedback?.(message.id, 'thumbs_down')}
                className={`p-2 rounded-xl backdrop-blur-sm border shadow-lg hover:shadow-xl transition-all duration-200 hover:-translate-y-0.5 ${
                  feedback === 'thumbs_down'
                    ? 'bg-red-500/20 border-red-500/40 text-red-300'
                    : 'bg-[#2a2a3e]/90 border-[#3a3a4e]/70 hover:bg-red-500/10 text-slate-400 hover:text-red-300'
                }`}
                title="Poor response"
              >
                <svg className="w-3.5 h-3.5" fill={feedback === 'thumbs_down' ? 'currentColor' : 'none'} stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 14H5.236a2 2 0 01-1.789-2.894l3.5-7A2 2 0 018.736 3h4.018a2 2 0 01.485.06l3.76.94m-7 10v5a2 2 0 002 2h.096c.5 0 .905-.405.905-.904 0-.715.211-1.413.608-2.008L17 13V4m-7 10h2m5-10h2a2 2 0 012 2v6a2 2 0 01-2 2h-2.5" />
                </svg>
              </button>
            </div>
          )}
          
          {/* Copy button for user messages */}
          {message.content && !isStreaming && isUser && (
            <button
              onClick={handleCopy}
              className={`absolute -bottom-1 left-0 -translate-x-full -ml-1 opacity-0 group-hover:opacity-100 p-1.5 rounded-lg bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 text-gray-500 dark:text-gray-400 transition-opacity`}
              title="Copy to clipboard"
            >
              {copied ? (
                <svg className="w-4 h-4 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                </svg>
              ) : (
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
                </svg>
              )}
            </button>
          )}
        </div>
        
        {/* Timestamp */}
        <div className={`text-xs text-gray-400 dark:text-gray-500 mt-1 ${isUser ? 'text-right' : ''}`}>
          {formatTime(message.timestamp)}
          {isStreaming && !hasReasoningSteps && (
            <span className="ml-2 text-indigo-500 dark:text-indigo-400">● Generating...</span>
          )}
        </div>
      </div>
    </div>
  )
}

// Reasoning Steps Component - Shows what the AI is doing
function ReasoningSteps({ steps }: { steps: ReasoningStep[] }) {
  const [isExpanded, setIsExpanded] = useState(true)
  
  // Get current active step
  const runningStep = steps.find(s => s.status === 'running')
  const completedCount = steps.filter(s => s.status === 'completed').length
  
  // Get unique models being used
  const activeModels = [...new Set(steps.filter(s => s.model).map(s => s.model))]
  
  return (
    <div className="mb-3 bg-gray-50 dark:bg-gray-800/50 rounded-xl p-3 border border-gray-200 dark:border-gray-700">
      {/* Header */}
      <button 
        onClick={() => setIsExpanded(!isExpanded)}
        className="flex items-center justify-between w-full text-left"
      >
        <div className="flex items-center gap-2">
          <div className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
          <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
            {runningStep?.label || 'Processing...'}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {/* Show active models */}
          {activeModels.length > 0 && (
            <div className="flex items-center gap-1">
              {activeModels.slice(0, 3).map((model) => (
                <span 
                  key={model}
                  className="px-1.5 py-0.5 text-[9px] bg-purple-100 dark:bg-purple-900/30 text-purple-600 dark:text-purple-400 rounded-md"
                  title={model}
                >
                  {model}
                </span>
              ))}
              {activeModels.length > 3 && (
                <span className="text-[9px] text-gray-400">+{activeModels.length - 3}</span>
              )}
            </div>
          )}
          <span className="text-xs text-gray-500 dark:text-gray-400">
            {completedCount}/{steps.length}
          </span>
          <svg 
            className={`w-4 h-4 text-gray-400 transition-transform ${isExpanded ? 'rotate-180' : ''}`}
            fill="none" stroke="currentColor" viewBox="0 0 24 24"
          >
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
          </svg>
        </div>
      </button>
      
      {/* Expanded Steps */}
      {isExpanded && (
        <div className="mt-3 space-y-2">
          {steps.map((step) => (
            <div key={step.id} className="flex items-center gap-2 text-xs">
              {/* Status Icon */}
              {step.status === 'completed' ? (
                <svg className="w-4 h-4 text-green-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                </svg>
              ) : step.status === 'running' ? (
                <div className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
              ) : step.status === 'failed' ? (
                <svg className="w-4 h-4 text-red-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                </svg>
              ) : (
                <div className="w-4 h-4 rounded-full border-2 border-gray-300 dark:border-gray-600" />
              )}
              
              {/* Label */}
              <span className={`flex-1 ${
                step.status === 'completed' ? 'text-gray-500 dark:text-gray-400' : 
                step.status === 'running' ? 'text-gray-700 dark:text-gray-200 font-medium' : 
                'text-gray-400 dark:text-gray-500'
              }`}>
                {step.label}
              </span>
              
              {/* Model badge for completed steps */}
              {step.model && step.status === 'completed' && (
                <span className="px-1.5 py-0.5 text-[9px] bg-gray-100 dark:bg-gray-700 text-gray-500 dark:text-gray-400 rounded">
                  {step.model}
                </span>
              )}
              
              {/* Summary for completed steps */}
              {step.summary && step.status === 'completed' && (
                <span className="text-gray-400 dark:text-gray-500 truncate max-w-[120px]">
                  {step.summary}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// Download Button Component - Simple
function DownloadButton({ file }: { file: { filename: string; content: string; preview: string } }) {
  const handleDownload = () => {
    const blob = new Blob([file.content], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = file.filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }

  return (
    <button
      onClick={handleDownload}
      className="flex items-center gap-2 px-3 py-1.5 bg-gray-200 dark:bg-gray-600 hover:bg-gray-300 dark:hover:bg-gray-500 rounded-lg text-xs transition-colors"
    >
      <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
      </svg>
      {file.filename}
    </button>
  )
}

// Streaming Indicator
function StreamingIndicator({ model }: { model?: string }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex gap-1">
        <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
        <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
        <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
      </div>
      {model && (
        <span className="text-[10px] text-gray-500 dark:text-gray-400 italic">
          {model} is thinking...
        </span>
      )}
    </div>
  )
}

// Time formatter
function formatTime(date: Date): string {
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export default ChatPage
