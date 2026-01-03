/**
 * DiscussionPanel - Real-time multi-model discussion viewer
 * 
 * Shows multiple LLMs discussing and collaborating on answers.
 * Streams updates in real-time via WebSocket/SSE.
 */

import { useState, useEffect, useRef, useCallback } from 'react'
import { 
  Discussion, 
  DiscussionMode,
  DiscussionEvent,
  DiscussionPhase,
  ModelResponse,
  DiscussionTurn,
} from '@/types'
import { api } from '@/api'

// Model avatar colors based on role
const roleColors: Record<string, { bg: string; text: string; border: string }> = {
  advocate: { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-700 dark:text-blue-300', border: 'border-blue-300 dark:border-blue-700' },
  critic: { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-700 dark:text-red-300', border: 'border-red-300 dark:border-red-700' },
  judge: { bg: 'bg-purple-100 dark:bg-purple-900/30', text: 'text-purple-700 dark:text-purple-300', border: 'border-purple-300 dark:border-purple-700' },
  contributor: { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-700 dark:text-green-300', border: 'border-green-300 dark:border-green-700' },
  synthesizer: { bg: 'bg-yellow-100 dark:bg-yellow-900/30', text: 'text-yellow-700 dark:text-yellow-300', border: 'border-yellow-300 dark:border-yellow-700' },
  generator: { bg: 'bg-indigo-100 dark:bg-indigo-900/30', text: 'text-indigo-700 dark:text-indigo-300', border: 'border-indigo-300 dark:border-indigo-700' },
  reviewer: { bg: 'bg-orange-100 dark:bg-orange-900/30', text: 'text-orange-700 dark:text-orange-300', border: 'border-orange-300 dark:border-orange-700' },
  improver: { bg: 'bg-teal-100 dark:bg-teal-900/30', text: 'text-teal-700 dark:text-teal-300', border: 'border-teal-300 dark:border-teal-700' },
  analyst: { bg: 'bg-cyan-100 dark:bg-cyan-900/30', text: 'text-cyan-700 dark:text-cyan-300', border: 'border-cyan-300 dark:border-cyan-700' },
  researcher: { bg: 'bg-pink-100 dark:bg-pink-900/30', text: 'text-pink-700 dark:text-pink-300', border: 'border-pink-300 dark:border-pink-700' },
}

const defaultColors = { bg: 'bg-gray-100 dark:bg-gray-800', text: 'text-gray-700 dark:text-gray-300', border: 'border-gray-300 dark:border-gray-600' }

// Phase display info
const phaseInfo: Record<string, { icon: string; label: string; color: string }> = {
  initializing: { icon: '⚡', label: 'Starting', color: 'text-gray-500' },
  generating: { icon: '💭', label: 'Models Discussing', color: 'text-blue-500' },
  critiquing: { icon: '🔍', label: 'Reviewing', color: 'text-orange-500' },
  synthesizing: { icon: '✨', label: 'Synthesizing', color: 'text-purple-500' },
  voting: { icon: '🗳️', label: 'Voting', color: 'text-indigo-500' },
  complete: { icon: '✅', label: 'Complete', color: 'text-green-500' },
  stopped: { icon: '⏹️', label: 'Stopped', color: 'text-amber-500' },
}

// Mode display info
const modeInfo: Record<DiscussionMode, { icon: string; label: string; description: string }> = {
  debate: { icon: '⚔️', label: 'Debate', description: 'Models argue different perspectives' },
  consensus: { icon: '🤝', label: 'Consensus', description: 'Models work toward agreement' },
  review: { icon: '📝', label: 'Review', description: 'Generate, critique, improve cycle' },
  round_robin: { icon: '🔄', label: 'Round Robin', description: 'Each model builds on previous' },
  expert_panel: { icon: '👥', label: 'Expert Panel', description: 'Specialists provide expertise' },
}

interface StreamingResponse {
  model_id: string
  content: string
  role: string
  model_name: string
}

interface DiscussionPanelProps {
  discussionId: string
  onComplete?: (discussion: Discussion) => void
  onClose?: () => void
  compact?: boolean
}

export function DiscussionPanel({ discussionId, onComplete, onClose, compact = false }: DiscussionPanelProps) {
  const [discussion, setDiscussion] = useState<Discussion | null>(null)
  const [streamingResponses, setStreamingResponses] = useState<Map<string, StreamingResponse>>(new Map())
  const [synthesisContent, setSynthesisContent] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [isConnected, setIsConnected] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const wsRef = useRef<WebSocket | null>(null)

  // Stop discussion handler
  const handleStop = useCallback(async () => {
    if (!discussionId || isStopping) return
    
    setIsStopping(true)
    try {
      await api.stopDiscussion(discussionId)
      // The WebSocket will receive the stopped event
    } catch (err) {
      console.error('Failed to stop discussion:', err)
      setError('Failed to stop discussion')
    }
    setIsStopping(false)
  }, [discussionId, isStopping])

  // Auto-scroll to bottom
  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  useEffect(() => {
    scrollToBottom()
  }, [discussion?.turns, streamingResponses, synthesisContent, scrollToBottom])

  // Connect to WebSocket for real-time updates
  useEffect(() => {
    if (!discussionId) return

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${protocol}//localhost:8000/api/v1/discussions/${discussionId}/ws`
    
    console.log('🔌 Connecting to discussion WebSocket:', wsUrl)
    const ws = new WebSocket(wsUrl)
    wsRef.current = ws

    ws.onopen = () => {
      console.log('✅ Discussion WebSocket connected')
      setIsConnected(true)
      setError(null)
    }

    ws.onmessage = (event) => {
      try {
        const data: DiscussionEvent = JSON.parse(event.data)
        handleDiscussionEvent(data)
      } catch (e) {
        console.error('Failed to parse discussion event:', e)
      }
    }

    ws.onerror = (err) => {
      console.error('❌ Discussion WebSocket error:', err)
      setError('Connection error')
    }

    ws.onclose = () => {
      console.log('🔌 Discussion WebSocket closed')
      setIsConnected(false)
    }

    return () => {
      ws.close()
    }
  }, [discussionId])

  const handleDiscussionEvent = useCallback((event: DiscussionEvent) => {
    switch (event.type) {
      case 'initial_state':
      case 'discussion_started':
        if (event.discussion) {
          setDiscussion(event.discussion)
        }
        break

      case 'phase_changed':
        setDiscussion(prev => prev ? { ...prev, phase: event.phase! } : null)
        break

      case 'token':
        // Real-time token streaming from a model
        if (event.model_id && event.token !== undefined) {
          setStreamingResponses(prev => {
            const newMap = new Map(prev)
            const existing = newMap.get(event.model_id!) || {
              model_id: event.model_id!,
              content: '',
              role: event.role || '',
              model_name: event.model_name || event.model_id!,
            }
            newMap.set(event.model_id!, {
              ...existing,
              content: existing.content + event.token,
              role: event.role || existing.role,
              model_name: event.model_name || existing.model_name,
            })
            return newMap
          })
        }
        break

      case 'model_response':
        // Complete response from a model
        if (event.response) {
          // Clear streaming for this model
          setStreamingResponses(prev => {
            const newMap = new Map(prev)
            newMap.delete(event.response!.model_id)
            return newMap
          })
          // Update discussion with complete response
          setDiscussion(prev => {
            if (!prev) return null
            const turns = [...prev.turns]
            const turnIndex = (event.turn || 1) - 1
            if (!turns[turnIndex]) {
              turns[turnIndex] = { turn_number: event.turn || 1, responses: [], consensus_reached: false }
            }
            turns[turnIndex].responses.push(event.response!)
            return { ...prev, turns }
          })
        }
        break

      case 'turn_completed':
        if (event.turn) {
          const turnData = event as unknown as { turn: DiscussionTurn }
          setDiscussion(prev => {
            if (!prev) return null
            const turns = [...prev.turns]
            const turnIndex = turnData.turn.turn_number - 1
            turns[turnIndex] = turnData.turn
            return { ...prev, turns }
          })
          // Clear all streaming responses for new turn
          setStreamingResponses(new Map())
        }
        break

      case 'synthesis_token':
        if (event.token !== undefined) {
          setSynthesisContent(prev => prev + event.token)
        }
        break

      case 'discussion_completed':
        if (event.discussion) {
          setDiscussion(event.discussion)
          setIsStopping(false)
          onComplete?.(event.discussion)
        }
        break

      case 'discussion_stopped':
        // Discussion was stopped by user - update phase to show stopped state
        if (event.discussion) {
          const stoppedDiscussion = {
            ...event.discussion,
            phase: 'stopped' as DiscussionPhase, // Override phase to show stopped
          }
          setDiscussion(stoppedDiscussion)
          setIsStopping(false)
          setStreamingResponses(new Map()) // Clear streaming
          setSynthesisContent('') // Clear synthesis
          onComplete?.(stoppedDiscussion)
        }
        break

      case 'error':
        setError(event.error || 'Unknown error')
        setIsStopping(false)
        break

      case 'keepalive':
      case 'ping':
        // Ignore keepalive messages
        break
    }
  }, [onComplete])

  if (!discussion && !error) {
    return (
      <div className="flex items-center justify-center p-8 h-full bg-[#1a1a2e]">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-emerald-500" />
        <span className="ml-3 text-slate-400">Connecting to discussion...</span>
      </div>
    )
  }

  if (error) {
    return (
      <div className="p-4 bg-red-900/20 rounded-lg m-4">
        <p className="text-red-400">❌ {error}</p>
        <button 
          onClick={onClose}
          className="mt-2 text-sm text-red-400 hover:underline"
        >
          Close
        </button>
      </div>
    )
  }

  if (!discussion) return null

  const phase = phaseInfo[discussion.phase] || phaseInfo.generating
  const mode = modeInfo[discussion.mode] || modeInfo.consensus

  return (
    <div className={`flex flex-col bg-[#1a1a2e] overflow-hidden ${compact ? 'h-96' : 'h-full'}`}>
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-[#2a2a3e] bg-[#1a1a2e]">
        <div className="flex items-center gap-3">
          <span className="text-2xl">{mode.icon}</span>
          <div>
            <h3 className="font-medium text-slate-100">
              {mode.label} Mode
            </h3>
            <p className="text-xs text-slate-500">{mode.description}</p>
          </div>
        </div>
        
        <div className="flex items-center gap-3">
          {/* Connection status */}
          <div className={`flex items-center gap-1 text-xs ${isConnected ? 'text-emerald-400' : 'text-slate-500'}`}>
            <div className={`w-2 h-2 rounded-full ${isConnected ? 'bg-emerald-400 animate-pulse' : 'bg-slate-500'}`} />
            {isConnected ? 'Live' : 'Disconnected'}
          </div>
          
          {/* Phase indicator */}
          <div className={`flex items-center gap-1 px-2 py-1 rounded-full bg-[#2a2a3e] ${phase.color}`}>
            <span>{phase.icon}</span>
            <span className="text-xs font-medium">{phase.label}</span>
          </div>
          
          {/* Stop button - show when discussion is running */}
          {discussion.phase !== 'complete' && (
            <button 
              onClick={handleStop}
              disabled={isStopping}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-500/20 border border-red-500/40 text-red-400 hover:bg-red-500/30 hover:text-red-300 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              title="Stop discussion immediately"
            >
              {isStopping ? (
                <svg className="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                </svg>
              ) : (
                <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                  <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM8 7a1 1 0 00-1 1v4a1 1 0 001 1h4a1 1 0 001-1V8a1 1 0 00-1-1H8z" clipRule="evenodd" />
                </svg>
              )}
              <span className="text-xs font-medium">Stop</span>
            </button>
          )}
          
          {onClose && (
            <button 
              onClick={onClose}
              className="p-1.5 hover:bg-[#2a2a3e] rounded-lg text-slate-400 hover:text-slate-200 transition-colors"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          )}
        </div>
      </div>

      {/* Participating models */}
      <div className="flex gap-2 px-4 py-2 border-b border-[#2a2a3e] overflow-x-auto bg-[#1a1a2e]/50">
        {discussion.participating_models.map((model) => {
          const colors = roleColors[model.role] || defaultColors
          return (
            <div 
              key={model.model}
              className={`flex items-center gap-2 px-3 py-1.5 rounded-full border ${colors.bg} ${colors.border}`}
            >
              <div className={`w-2 h-2 rounded-full ${colors.text.replace('text-', 'bg-')}`} />
              <span className={`text-xs font-medium ${colors.text}`}>
                {model.name}
              </span>
              <span className={`text-[10px] opacity-70 ${colors.text}`}>
                ({model.role})
              </span>
            </div>
          )
        })}
      </div>

      {/* Query */}
      <div className="px-4 py-3 bg-indigo-500/10 border-b border-indigo-500/20">
        <p className="text-sm text-indigo-300">
          <span className="font-medium text-indigo-400">Question:</span> {discussion.query}
        </p>
      </div>

      {/* Discussion turns */}
      <div className="flex-1 overflow-y-auto p-4 space-y-6 bg-[#12121e]">
        {discussion.turns.map((turn) => (
          <div key={turn.turn_number} className="space-y-4">
            {/* Turn header */}
            <div className="flex items-center gap-2">
              <div className="h-px flex-1 bg-[#2a2a3e]" />
              <span className="text-xs text-slate-500 px-2">Turn {turn.turn_number}</span>
              {turn.consensus_reached && (
                <span className="text-xs text-emerald-400 px-2">✓ Consensus</span>
              )}
              <div className="h-px flex-1 bg-[#2a2a3e]" />
            </div>

            {/* Model responses */}
            {turn.responses.map((response, idx) => (
              <ModelResponseBubble key={`${turn.turn_number}-${idx}`} response={response} />
            ))}
          </div>
        ))}

        {/* Streaming responses (not yet complete) */}
        {streamingResponses.size > 0 && (
          <div className="space-y-4">
            {Array.from(streamingResponses.values()).map((sr) => (
              <ModelResponseBubble 
                key={sr.model_id}
                response={{
                  model_id: sr.model_id,
                  model_name: sr.model_name,
                  role: sr.role,
                  content: sr.content,
                  confidence: 0,
                  timestamp: new Date().toISOString(),
                  tokens_used: 0,
                  phase: 'generating',
                }}
                isStreaming
              />
            ))}
          </div>
        )}

        {/* Synthesis section */}
        {(discussion.phase === 'synthesizing' || discussion.final_answer) && (
          <div className="mt-6 pt-4 border-t-2 border-dashed border-purple-500/30">
            <div className="flex items-center gap-2 mb-3">
              <span className="text-lg">✨</span>
              <h4 className="font-medium text-purple-400">
                Final Synthesis
              </h4>
            </div>
            <div className="bg-purple-500/10 rounded-lg p-4 border border-purple-500/30">
              <p className="text-sm text-slate-200 whitespace-pre-wrap">
                {discussion.final_answer || synthesisContent}
                {discussion.phase === 'synthesizing' && !discussion.final_answer && (
                  <span className="inline-block w-2 h-4 bg-purple-500 animate-pulse ml-1" />
                )}
              </p>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Footer with stats */}
      {discussion.phase === 'complete' && (
        <div className="px-4 py-2 border-t border-[#2a2a3e] bg-[#1a1a2e]">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>
              {discussion.turns.length} turn{discussion.turns.length !== 1 ? 's' : ''} • 
              {discussion.participating_models.length} models
            </span>
            <span>
              Completed {discussion.completed_at ? new Date(discussion.completed_at).toLocaleTimeString() : ''}
            </span>
          </div>
        </div>
      )}
    </div>
  )
}

// Individual model response bubble
interface ModelResponseBubbleProps {
  response: ModelResponse
  isStreaming?: boolean
}

function ModelResponseBubble({ response, isStreaming = false }: ModelResponseBubbleProps) {
  const colors = roleColors[response.role] || defaultColors

  return (
    <div className={`flex gap-3 ${response.role === 'synthesizer' ? 'ml-8' : ''}`}>
      {/* Avatar */}
      <div className={`flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center ${colors.bg} ${colors.border} border`}>
        <span className={`text-xs font-bold ${colors.text}`}>
          {response.model_name.charAt(0).toUpperCase()}
        </span>
      </div>

      {/* Content */}
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-1">
          <span className={`text-sm font-medium ${colors.text}`}>
            {response.model_name}
          </span>
          <span className={`text-xs px-1.5 py-0.5 rounded ${colors.bg} ${colors.text}`}>
            {response.role}
          </span>
          {isStreaming && (
            <span className="text-xs text-blue-500 animate-pulse">typing...</span>
          )}
        </div>
        
        <div className={`rounded-lg p-3 ${colors.bg} border ${colors.border}`}>
          <p className="text-sm text-slate-200 whitespace-pre-wrap">
            {response.content}
            {isStreaming && (
              <span className="inline-block w-2 h-4 bg-current animate-pulse ml-1 opacity-50" />
            )}
          </p>
        </div>

        {/* Confidence indicator */}
        {response.confidence > 0 && !isStreaming && (
          <div className="flex items-center gap-2 mt-1">
            <div className="h-1 w-16 bg-[#2a2a3e] rounded-full overflow-hidden">
              <div 
                className={`h-full ${response.confidence > 0.7 ? 'bg-emerald-500' : response.confidence > 0.4 ? 'bg-yellow-500' : 'bg-red-500'}`}
                style={{ width: `${response.confidence * 100}%` }}
              />
            </div>
            <span className="text-[10px] text-slate-500">
              {Math.round(response.confidence * 100)}% confident
            </span>
          </div>
        )}
      </div>
    </div>
  )
}

export default DiscussionPanel
