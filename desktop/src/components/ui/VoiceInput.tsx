/**
 * VoiceInput - Voice recording button for speech-to-text
 * 
 * A modern voice input button that handles recording, transcription,
 * and visual feedback for the user.
 */

import { useState, useCallback } from 'react'
import { useVoice } from '@/hooks/useVoice'

interface VoiceInputProps {
  onTranscription: (text: string) => void
  disabled?: boolean
  className?: string
}

export function VoiceInput({ onTranscription, disabled = false, className = '' }: VoiceInputProps) {
  const {
    isRecording,
    isTranscribing,
    recordingDuration,
    error,
    startRecording,
    stopRecording,
    transcribe,
    clearError,
  } = useVoice()

  const [showTooltip, setShowTooltip] = useState(false)

  const handleClick = useCallback(async () => {
    clearError()

    if (isRecording) {
      // Stop recording and transcribe
      const audioBase64 = await stopRecording()
      if (audioBase64) {
        const text = await transcribe(audioBase64)
        if (text) {
          onTranscription(text)
        }
      }
    } else {
      // Start recording
      await startRecording()
    }
  }, [isRecording, startRecording, stopRecording, transcribe, onTranscription, clearError])

  const formatDuration = (seconds: number): string => {
    const mins = Math.floor(seconds / 60)
    const secs = Math.floor(seconds % 60)
    return `${mins}:${secs.toString().padStart(2, '0')}`
  }

  const isProcessing = isRecording || isTranscribing

  return (
    <div className={`relative inline-flex items-center ${className}`}>
      <button
        onClick={handleClick}
        disabled={disabled || isTranscribing}
        onMouseEnter={() => setShowTooltip(true)}
        onMouseLeave={() => setShowTooltip(false)}
        className={`
          relative flex items-center justify-center
          w-10 h-10 rounded-full
          transition-all duration-200
          focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-violet-500
          ${disabled || isTranscribing
            ? 'bg-slate-700 text-slate-500 cursor-not-allowed'
            : isRecording
              ? 'bg-red-500 text-white animate-pulse hover:bg-red-600'
              : 'bg-slate-700 text-slate-300 hover:bg-violet-600 hover:text-white'
          }
        `}
        aria-label={isRecording ? 'Stop recording' : 'Start voice input'}
      >
        {isTranscribing ? (
          // Loading spinner
          <svg className="w-5 h-5 animate-spin" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
          </svg>
        ) : isRecording ? (
          // Stop icon
          <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
            <rect x="6" y="6" width="12" height="12" rx="2" />
          </svg>
        ) : (
          // Microphone icon
          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
          </svg>
        )}

        {/* Recording indicator ring */}
        {isRecording && (
          <span className="absolute inset-0 rounded-full animate-ping bg-red-400 opacity-30" />
        )}
      </button>

      {/* Duration display */}
      {isRecording && (
        <span className="ml-2 text-sm font-mono text-red-400">
          {formatDuration(recordingDuration)}
        </span>
      )}

      {/* Tooltip */}
      {showTooltip && !isProcessing && (
        <div className="absolute bottom-full left-1/2 transform -translate-x-1/2 mb-2 px-2 py-1 text-xs text-white bg-slate-800 rounded shadow-lg whitespace-nowrap z-10">
          {disabled ? 'Voice input unavailable' : 'Click to record voice message'}
        </div>
      )}

      {/* Error display */}
      {error && (
        <div className="absolute top-full left-0 mt-1 px-2 py-1 text-xs text-red-400 bg-red-900/20 rounded max-w-xs z-10">
          {error}
        </div>
      )}
    </div>
  )
}

export default VoiceInput
