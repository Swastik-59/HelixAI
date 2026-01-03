/**
 * VoiceMode - Full voice conversation mode
 * 
 * Enables hands-free voice conversations with push-to-talk
 * and automatic TTS playback of responses.
 */

import { useState, useCallback, useEffect, useRef } from 'react'
import { useVoice } from '@/hooks/useVoice'
import { api } from '@/api'

interface VoiceModeProps {
  onMessage: (text: string) => void
  lastAssistantMessage?: string
  isWaitingForResponse?: boolean
  className?: string
}

export function VoiceMode({
  onMessage,
  lastAssistantMessage,
  isWaitingForResponse = false,
  className = '',
}: VoiceModeProps) {
  const [isVoiceModeActive, setIsVoiceModeActive] = useState(false)
  const [autoSpeak, setAutoSpeak] = useState(true)
  const [selectedVoice, setSelectedVoice] = useState<string | undefined>()
  const [voices, setVoices] = useState<Array<{id: string; name: string; engine: string}>>([])

  const {
    isRecording,
    isTranscribing,
    isSynthesizing,
    isPlaying,
    recordingDuration,
    error,
    startRecording,
    stopRecording,
    transcribe,
    synthesize,
    playAudio,
    stopAudio,
    clearError,
  } = useVoice()

  const lastSpokenRef = useRef<string>('')
  const isHoldingRef = useRef(false)

  // Load available voices on mount
  useEffect(() => {
    api.getAvailableVoices().then((result) => {
      setVoices(result.voices)
      if (result.voices.length > 0 && !selectedVoice) {
        setSelectedVoice(result.voices[0].id)
      }
    }).catch(console.error)
  }, [selectedVoice])

  // Auto-speak assistant responses
  useEffect(() => {
    if (
      autoSpeak &&
      isVoiceModeActive &&
      lastAssistantMessage &&
      lastAssistantMessage !== lastSpokenRef.current &&
      !isWaitingForResponse &&
      !isSynthesizing &&
      !isPlaying
    ) {
      lastSpokenRef.current = lastAssistantMessage
      synthesize(lastAssistantMessage, selectedVoice).then((audio) => {
        if (audio) {
          playAudio(audio)
        }
      })
    }
  }, [
    autoSpeak,
    isVoiceModeActive,
    lastAssistantMessage,
    isWaitingForResponse,
    isSynthesizing,
    isPlaying,
    selectedVoice,
    synthesize,
    playAudio,
  ])

  // Handle keyboard shortcuts (space to talk)
  useEffect(() => {
    if (!isVoiceModeActive) return

    const handleKeyDown = async (e: KeyboardEvent) => {
      if (e.code === 'Space' && !e.repeat && !isHoldingRef.current && !isTranscribing) {
        e.preventDefault()
        isHoldingRef.current = true
        stopAudio() // Stop any playing audio
        clearError()
        await startRecording()
      }
    }

    const handleKeyUp = async (e: KeyboardEvent) => {
      if (e.code === 'Space' && isHoldingRef.current) {
        e.preventDefault()
        isHoldingRef.current = false
        const audio = await stopRecording()
        if (audio) {
          const text = await transcribe(audio)
          if (text) {
            onMessage(text)
          }
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('keyup', handleKeyUp)

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('keyup', handleKeyUp)
    }
  }, [isVoiceModeActive, isTranscribing, startRecording, stopRecording, transcribe, onMessage, stopAudio, clearError])

  const handleToggleVoiceMode = useCallback(() => {
    if (isVoiceModeActive) {
      // Deactivate
      setIsVoiceModeActive(false)
      if (isRecording) {
        stopRecording()
      }
      stopAudio()
    } else {
      // Activate
      setIsVoiceModeActive(true)
      lastSpokenRef.current = lastAssistantMessage || ''
    }
  }, [isVoiceModeActive, isRecording, stopRecording, stopAudio, lastAssistantMessage])

  const formatDuration = (seconds: number): string => {
    const mins = Math.floor(seconds / 60)
    const secs = Math.floor(seconds % 60)
    return `${mins}:${secs.toString().padStart(2, '0')}`
  }

  const getStatusText = (): string => {
    if (isTranscribing) return 'Transcribing...'
    if (isSynthesizing) return 'Generating speech...'
    if (isPlaying) return 'Speaking...'
    if (isRecording) return `Recording ${formatDuration(recordingDuration)}`
    if (isWaitingForResponse) return 'Thinking...'
    return 'Press and hold Space to talk'
  }

  if (!isVoiceModeActive) {
    return (
      <button
        onClick={handleToggleVoiceMode}
        className={`
          flex items-center gap-2 px-3 py-2 rounded-lg
          bg-slate-700/50 text-slate-400 hover:bg-violet-600/20 hover:text-violet-400
          transition-colors
          ${className}
        `}
        title="Enable voice mode"
      >
        <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
        </svg>
        <span className="text-sm">Voice Mode</span>
      </button>
    )
  }

  return (
    <div className={`flex flex-col gap-3 p-4 bg-slate-800/80 rounded-xl border border-violet-500/30 ${className}`}>
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className={`w-3 h-3 rounded-full ${isRecording ? 'bg-red-500 animate-pulse' : 'bg-green-500'}`} />
          <span className="text-sm font-medium text-violet-400">Voice Mode Active</span>
        </div>
        <button
          onClick={handleToggleVoiceMode}
          className="text-slate-400 hover:text-white transition-colors"
          title="Exit voice mode"
        >
          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      </div>

      {/* Status */}
      <div className="flex flex-col items-center gap-2 py-4">
        <div className={`
          w-16 h-16 rounded-full flex items-center justify-center
          transition-all duration-300
          ${isRecording 
            ? 'bg-red-500 scale-110' 
            : isPlaying 
              ? 'bg-violet-500 animate-pulse'
              : 'bg-slate-700'
          }
        `}>
          {isRecording ? (
            <svg className="w-8 h-8 text-white" fill="currentColor" viewBox="0 0 24 24">
              <rect x="6" y="6" width="12" height="12" rx="2" />
            </svg>
          ) : isPlaying ? (
            <svg className="w-8 h-8 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15.536 8.464a5 5 0 010 7.072m2.828-9.9a9 9 0 010 12.728M5.586 15.536a5 5 0 001.414 1.414m2.828-9.9a9 9 0 012.828-2.828" />
            </svg>
          ) : (
            <svg className="w-8 h-8 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
            </svg>
          )}
        </div>
        
        <p className="text-sm text-slate-400">{getStatusText()}</p>
        
        {error && (
          <p className="text-xs text-red-400">{error}</p>
        )}
      </div>

      {/* Controls */}
      <div className="flex items-center justify-between pt-2 border-t border-slate-700">
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={autoSpeak}
            onChange={(e) => setAutoSpeak(e.target.checked)}
            className="w-4 h-4 rounded bg-slate-700 border-slate-600 text-violet-500 focus:ring-violet-500 focus:ring-offset-0"
          />
          <span className="text-xs text-slate-400">Auto-speak responses</span>
        </label>

        {voices.length > 0 && (
          <select
            value={selectedVoice}
            onChange={(e) => setSelectedVoice(e.target.value)}
            className="text-xs bg-slate-700 text-slate-300 rounded px-2 py-1 border-none focus:ring-1 focus:ring-violet-500"
          >
            {voices.map((voice) => (
              <option key={voice.id} value={voice.id}>
                {voice.name}
              </option>
            ))}
          </select>
        )}
      </div>

      {/* Instructions */}
      <div className="text-xs text-slate-500 text-center">
        <kbd className="px-1.5 py-0.5 bg-slate-700 rounded font-mono">Space</kbd> to talk • 
        <kbd className="px-1.5 py-0.5 bg-slate-700 rounded font-mono ml-1">Esc</kbd> to exit
      </div>
    </div>
  )
}

export default VoiceMode
