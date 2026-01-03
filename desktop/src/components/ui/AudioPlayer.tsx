/**
 * AudioPlayer - Audio playback component with TTS support
 * 
 * A modern audio player that can play synthesized speech
 * and display playback controls.
 */

import { useState, useRef, useEffect, useCallback } from 'react'

interface AudioPlayerProps {
  audioBase64?: string
  audioUrl?: string
  onPlayStateChange?: (isPlaying: boolean) => void
  autoPlay?: boolean
  className?: string
  compact?: boolean
}

export function AudioPlayer({
  audioBase64,
  audioUrl,
  onPlayStateChange,
  autoPlay = false,
  className = '',
  compact = false,
}: AudioPlayerProps) {
  const [isPlaying, setIsPlaying] = useState(false)
  const [duration, setDuration] = useState(0)
  const [currentTime, setCurrentTime] = useState(0)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const audioRef = useRef<HTMLAudioElement | null>(null)
  const progressRef = useRef<HTMLDivElement>(null)

  // Initialize audio element
  useEffect(() => {
    const audio = new Audio()
    audioRef.current = audio

    audio.onloadedmetadata = () => {
      setDuration(audio.duration)
      setIsLoading(false)
    }

    audio.ontimeupdate = () => {
      setCurrentTime(audio.currentTime)
    }

    audio.onended = () => {
      setIsPlaying(false)
      setCurrentTime(0)
      onPlayStateChange?.(false)
    }

    audio.onerror = () => {
      setError('Failed to load audio')
      setIsLoading(false)
    }

    return () => {
      audio.pause()
      audio.src = ''
    }
  }, [onPlayStateChange])

  // Update audio source
  useEffect(() => {
    const audio = audioRef.current
    if (!audio) return

    setIsLoading(true)
    setError(null)

    if (audioBase64) {
      // Create blob URL from base64
      const binaryString = atob(audioBase64)
      const bytes = new Uint8Array(binaryString.length)
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i)
      }
      const blob = new Blob([bytes], { type: 'audio/wav' })
      audio.src = URL.createObjectURL(blob)
    } else if (audioUrl) {
      audio.src = audioUrl
    }

    if (autoPlay && (audioBase64 || audioUrl)) {
      audio.play().then(() => {
        setIsPlaying(true)
        onPlayStateChange?.(true)
      }).catch(() => {
        // Autoplay might be blocked by browser
        setIsLoading(false)
      })
    }
  }, [audioBase64, audioUrl, autoPlay, onPlayStateChange])

  const togglePlay = useCallback(() => {
    const audio = audioRef.current
    if (!audio) return

    if (isPlaying) {
      audio.pause()
      setIsPlaying(false)
      onPlayStateChange?.(false)
    } else {
      audio.play().then(() => {
        setIsPlaying(true)
        onPlayStateChange?.(true)
      }).catch((err) => {
        setError('Failed to play audio')
        console.error('Play failed:', err)
      })
    }
  }, [isPlaying, onPlayStateChange])

  const handleProgressClick = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    const audio = audioRef.current
    const progress = progressRef.current
    if (!audio || !progress || !duration) return

    const rect = progress.getBoundingClientRect()
    const percent = (e.clientX - rect.left) / rect.width
    audio.currentTime = percent * duration
  }, [duration])

  const formatTime = (seconds: number): string => {
    const mins = Math.floor(seconds / 60)
    const secs = Math.floor(seconds % 60)
    return `${mins}:${secs.toString().padStart(2, '0')}`
  }

  const progressPercent = duration > 0 ? (currentTime / duration) * 100 : 0

  if (!audioBase64 && !audioUrl) {
    return null
  }

  if (compact) {
    return (
      <div className={`inline-flex items-center gap-2 ${className}`}>
        <button
          onClick={togglePlay}
          disabled={isLoading}
          className={`
            flex items-center justify-center w-8 h-8 rounded-full
            transition-colors
            ${isLoading 
              ? 'bg-slate-700 text-slate-500' 
              : 'bg-violet-600 text-white hover:bg-violet-700'
            }
          `}
          aria-label={isPlaying ? 'Pause' : 'Play'}
        >
          {isLoading ? (
            <svg className="w-4 h-4 animate-spin" fill="none" viewBox="0 0 24 24">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
            </svg>
          ) : isPlaying ? (
            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">
              <rect x="6" y="4" width="4" height="16" rx="1" />
              <rect x="14" y="4" width="4" height="16" rx="1" />
            </svg>
          ) : (
            <svg className="w-4 h-4 ml-0.5" fill="currentColor" viewBox="0 0 24 24">
              <path d="M8 5v14l11-7z" />
            </svg>
          )}
        </button>
        
        {duration > 0 && (
          <span className="text-xs text-slate-400 font-mono">
            {formatTime(currentTime)} / {formatTime(duration)}
          </span>
        )}
      </div>
    )
  }

  return (
    <div className={`flex items-center gap-3 p-3 bg-slate-800/50 rounded-lg ${className}`}>
      {/* Play/Pause button */}
      <button
        onClick={togglePlay}
        disabled={isLoading}
        className={`
          flex items-center justify-center w-10 h-10 rounded-full
          transition-colors flex-shrink-0
          ${isLoading 
            ? 'bg-slate-700 text-slate-500' 
            : 'bg-violet-600 text-white hover:bg-violet-700'
          }
        `}
        aria-label={isPlaying ? 'Pause' : 'Play'}
      >
        {isLoading ? (
          <svg className="w-5 h-5 animate-spin" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
        ) : isPlaying ? (
          <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
            <rect x="6" y="4" width="4" height="16" rx="1" />
            <rect x="14" y="4" width="4" height="16" rx="1" />
          </svg>
        ) : (
          <svg className="w-5 h-5 ml-0.5" fill="currentColor" viewBox="0 0 24 24">
            <path d="M8 5v14l11-7z" />
          </svg>
        )}
      </button>

      {/* Progress bar */}
      <div className="flex-1 flex flex-col gap-1">
        <div
          ref={progressRef}
          onClick={handleProgressClick}
          className="h-2 bg-slate-700 rounded-full cursor-pointer overflow-hidden"
        >
          <div
            className="h-full bg-violet-500 rounded-full transition-all duration-100"
            style={{ width: `${progressPercent}%` }}
          />
        </div>

        {/* Time display */}
        <div className="flex justify-between text-xs text-slate-400 font-mono">
          <span>{formatTime(currentTime)}</span>
          <span>{formatTime(duration)}</span>
        </div>
      </div>

      {/* Error display */}
      {error && (
        <span className="text-xs text-red-400">{error}</span>
      )}
    </div>
  )
}

export default AudioPlayer
