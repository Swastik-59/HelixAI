/**
 * useVoice Hook - Voice recording and playback functionality
 * 
 * Provides audio recording (STT) and playback (TTS) capabilities
 * for the HelixAI desktop app.
 */

import { useState, useRef, useCallback } from 'react'
import { api } from '@/api'

export interface VoiceState {
  isRecording: boolean
  isPlaying: boolean
  isTranscribing: boolean
  isSynthesizing: boolean
  recordingDuration: number
  transcribedText: string | null
  error: string | null
}

export interface UseVoiceReturn extends VoiceState {
  startRecording: () => Promise<void>
  stopRecording: () => Promise<string | null>
  playAudio: (audioBase64: string, format?: string) => void
  stopAudio: () => void
  transcribe: (audioBase64: string, language?: string) => Promise<string | null>
  synthesize: (text: string, voice?: string) => Promise<string | null>
  clearError: () => void
}

export function useVoice(): UseVoiceReturn {
  const [state, setState] = useState<VoiceState>({
    isRecording: false,
    isPlaying: false,
    isTranscribing: false,
    isSynthesizing: false,
    recordingDuration: 0,
    transcribedText: null,
    error: null,
  })

  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const audioChunksRef = useRef<Blob[]>([])
  const audioContextRef = useRef<AudioContext | null>(null)
  const audioSourceRef = useRef<AudioBufferSourceNode | null>(null)
  const durationIntervalRef = useRef<number | null>(null)
  const startTimeRef = useRef<number>(0)

  // Start recording audio
  const startRecording = useCallback(async () => {
    try {
      setState(prev => ({ ...prev, error: null }))

      const stream = await navigator.mediaDevices.getUserMedia({ 
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
        } 
      })

      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: 'audio/webm;codecs=opus',
      })

      audioChunksRef.current = []
      mediaRecorderRef.current = mediaRecorder

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data)
        }
      }

      mediaRecorder.start(100) // Collect data every 100ms
      startTimeRef.current = Date.now()
      
      // Update duration every 100ms
      durationIntervalRef.current = window.setInterval(() => {
        const elapsed = (Date.now() - startTimeRef.current) / 1000
        setState(prev => ({ ...prev, recordingDuration: elapsed }))
      }, 100)

      setState(prev => ({ 
        ...prev, 
        isRecording: true,
        recordingDuration: 0,
      }))

    } catch (err) {
      console.error('Failed to start recording:', err)
      setState(prev => ({ 
        ...prev, 
        error: 'Failed to access microphone. Please check permissions.',
      }))
    }
  }, [])

  // Stop recording and return base64 audio
  const stopRecording = useCallback(async (): Promise<string | null> => {
    return new Promise((resolve) => {
      if (!mediaRecorderRef.current) {
        resolve(null)
        return
      }

      // Clear duration interval
      if (durationIntervalRef.current) {
        clearInterval(durationIntervalRef.current)
        durationIntervalRef.current = null
      }

      const mediaRecorder = mediaRecorderRef.current

      mediaRecorder.onstop = async () => {
        // Stop all tracks
        mediaRecorder.stream.getTracks().forEach(track => track.stop())

        // Combine chunks into blob
        const audioBlob = new Blob(audioChunksRef.current, { type: 'audio/webm' })
        
        // Convert to base64
        const reader = new FileReader()
        reader.onloadend = () => {
          const base64 = (reader.result as string).split(',')[1]
          setState(prev => ({ ...prev, isRecording: false }))
          resolve(base64)
        }
        reader.readAsDataURL(audioBlob)
      }

      mediaRecorder.stop()
    })
  }, [])

  // Play audio from base64
  const playAudio = useCallback((audioBase64: string, _format: string = 'wav') => {
    try {
      // Stop any currently playing audio
      if (audioSourceRef.current) {
        audioSourceRef.current.stop()
        audioSourceRef.current = null
      }

      // Create audio context if needed
      if (!audioContextRef.current) {
        audioContextRef.current = new AudioContext()
      }

      const audioContext = audioContextRef.current

      // Decode base64 to array buffer
      const binaryString = atob(audioBase64)
      const bytes = new Uint8Array(binaryString.length)
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i)
      }

      // Decode audio data
      audioContext.decodeAudioData(bytes.buffer, (audioBuffer) => {
        const source = audioContext.createBufferSource()
        source.buffer = audioBuffer
        source.connect(audioContext.destination)
        
        source.onended = () => {
          setState(prev => ({ ...prev, isPlaying: false }))
          audioSourceRef.current = null
        }

        audioSourceRef.current = source
        source.start(0)
        setState(prev => ({ ...prev, isPlaying: true }))
      })

    } catch (err) {
      console.error('Failed to play audio:', err)
      setState(prev => ({ 
        ...prev, 
        error: 'Failed to play audio',
      }))
    }
  }, [])

  // Stop audio playback
  const stopAudio = useCallback(() => {
    if (audioSourceRef.current) {
      audioSourceRef.current.stop()
      audioSourceRef.current = null
      setState(prev => ({ ...prev, isPlaying: false }))
    }
  }, [])

  // Transcribe audio to text
  const transcribe = useCallback(async (audioBase64: string, language?: string): Promise<string | null> => {
    try {
      setState(prev => ({ ...prev, isTranscribing: true, error: null }))

      const result = await api.transcribeAudio(audioBase64, language, 'webm')
      
      setState(prev => ({ 
        ...prev, 
        isTranscribing: false,
        transcribedText: result.text,
      }))

      return result.text

    } catch (err) {
      console.error('Transcription failed:', err)
      const errorMessage = err instanceof Error ? err.message : 'Transcription failed'
      setState(prev => ({ 
        ...prev, 
        isTranscribing: false,
        error: errorMessage,
      }))
      return null
    }
  }, [])

  // Synthesize text to speech
  const synthesize = useCallback(async (text: string, voice?: string): Promise<string | null> => {
    try {
      setState(prev => ({ ...prev, isSynthesizing: true, error: null }))

      const result = await api.synthesizeSpeech(text, voice)
      
      setState(prev => ({ ...prev, isSynthesizing: false }))

      return result.audio_base64

    } catch (err) {
      console.error('Synthesis failed:', err)
      const errorMessage = err instanceof Error ? err.message : 'Speech synthesis failed'
      setState(prev => ({ 
        ...prev, 
        isSynthesizing: false,
        error: errorMessage,
      }))
      return null
    }
  }, [])

  // Clear error
  const clearError = useCallback(() => {
    setState(prev => ({ ...prev, error: null }))
  }, [])

  return {
    ...state,
    startRecording,
    stopRecording,
    playAudio,
    stopAudio,
    transcribe,
    synthesize,
    clearError,
  }
}

export default useVoice
