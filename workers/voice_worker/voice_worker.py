"""
Voice Worker - Speech-to-Text (Whisper) and Text-to-Speech (Piper) capabilities

This worker handles:
1. Speech-to-Text (STT): Transcribes audio using OpenAI Whisper (local)
2. Text-to-Speech (TTS): Synthesizes speech using Piper TTS (local)

Both run 100% locally - no cloud APIs required.

Usage:
  python -m workers.voice_worker.voice_worker
"""
import asyncio
import os
import tempfile
import base64
import json
from datetime import datetime
from typing import Dict, Any, Optional
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from workers.base.worker import BaseWorker

# Voice configuration
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")  # tiny, base, small, medium, large
PIPER_VOICE = os.getenv("PIPER_VOICE", "en_US-lessac-medium")  # Piper voice model
AUDIO_DIR = Path(__file__).parent.parent.parent / "data" / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


class VoiceWorker(BaseWorker):
    """Voice Worker with Whisper STT and Piper TTS"""
    
    def __init__(self):
        super().__init__(worker_type="voice", capabilities=["voice", "stt", "tts"], health_port=8086)
        
        self.whisper_model = None
        self.piper_voice = None
        self.whisper_loaded = False
        self.piper_loaded = False
        
        # Configuration
        self.whisper_model_name = WHISPER_MODEL
        self.piper_voice_name = PIPER_VOICE
        
        print(f"🎤 Voice Worker initializing...")
        print(f"   Whisper model: {self.whisper_model_name}")
        print(f"   Piper voice: {self.piper_voice_name}")
        print(f"   Audio directory: {AUDIO_DIR}")
        print(f"   Health endpoint: http://0.0.0.0:{self.health_port}/health")
    
    async def _load_whisper(self):
        """Lazy-load Whisper model (uses ~1-2GB VRAM)"""
        if self.whisper_loaded:
            return True
        
        try:
            import whisper
            print(f"🔄 Loading Whisper model: {self.whisper_model_name}...")
            self.whisper_model = whisper.load_model(self.whisper_model_name)
            self.whisper_loaded = True
            print(f"✅ Whisper model loaded successfully")
            return True
        except ImportError:
            print("❌ Whisper not installed. Install with: pip install openai-whisper")
            return False
        except Exception as e:
            print(f"❌ Failed to load Whisper: {e}")
            return False
    
    async def _load_piper(self):
        """Lazy-load Piper TTS"""
        if self.piper_loaded:
            return True
        
        try:
            # Check if piper-tts is available
            import subprocess
            result = subprocess.run(["which", "piper"], capture_output=True, text=True)
            if result.returncode != 0:
                print("⚠️ Piper TTS not found. Using fallback TTS.")
                # Try espeak as fallback
                result = subprocess.run(["which", "espeak-ng"], capture_output=True, text=True)
                if result.returncode == 0:
                    self.piper_voice = "espeak"
                    self.piper_loaded = True
                    print("✅ Using espeak-ng as fallback TTS")
                    return True
                else:
                    print("❌ No TTS engine available. Install piper-tts or espeak-ng")
                    return False
            
            self.piper_voice = self.piper_voice_name
            self.piper_loaded = True
            print(f"✅ Piper TTS available: {self.piper_voice_name}")
            return True
        except Exception as e:
            print(f"❌ Failed to initialize Piper: {e}")
            return False
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute voice task - STT or TTS"""
        input_data = task_data.get("input_data", {})
        voice_action = input_data.get("action", "transcribe")  # transcribe, synthesize
        
        print(f"🎤 Voice task: {voice_action}")
        
        if voice_action == "transcribe":
            return await self._transcribe(input_data)
        elif voice_action == "synthesize":
            return await self._synthesize(input_data)
        else:
            return {
                "status": "failed",
                "error": f"Unknown voice action: {voice_action}",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
            }
    
    async def _transcribe(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Transcribe audio to text using Whisper"""
        audio_path = input_data.get("audio_path")
        audio_base64 = input_data.get("audio_base64")
        language = input_data.get("language", None)  # Auto-detect if not specified
        
        # Load Whisper if not already loaded
        if not await self._load_whisper():
            return {
                "status": "failed",
                "error": "Whisper model not available",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": 0.0,
            }
        
        temp_path = None
        try:
            # Handle base64 audio
            if audio_base64:
                audio_bytes = base64.b64decode(audio_base64)
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                    f.write(audio_bytes)
                    temp_path = f.name
                    audio_path = temp_path
            
            if not audio_path or not os.path.exists(audio_path):
                return {
                    "status": "failed",
                    "error": "No audio file provided or file not found",
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "confidence": 0.0,
                }
            
            print(f"🎧 Transcribing: {audio_path}")
            
            # Run transcription in thread pool to avoid blocking
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                lambda: self.whisper_model.transcribe(
                    audio_path,
                    language=language,
                    fp16=False  # Use fp32 for CPU compatibility
                )
            )
            
            text = result.get("text", "").strip()
            detected_language = result.get("language", "unknown")
            segments = result.get("segments", [])
            
            # Calculate confidence from segment probabilities
            if segments:
                avg_prob = sum(s.get("no_speech_prob", 0) for s in segments) / len(segments)
                confidence = max(0.0, 1.0 - avg_prob)
            else:
                confidence = 0.8 if text else 0.0
            
            print(f"✅ Transcribed: '{text[:50]}...' (language: {detected_language})")
            
            return {
                "status": "success",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": confidence,
                "output_data": {
                    "text": text,
                    "language": detected_language,
                    "segments": [
                        {
                            "start": s["start"],
                            "end": s["end"],
                            "text": s["text"],
                        }
                        for s in segments[:20]  # Limit segments
                    ],
                    "duration": segments[-1]["end"] if segments else 0,
                }
            }
        
        except Exception as e:
            print(f"❌ Transcription failed: {e}")
            return {
                "status": "failed",
                "error": str(e),
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": 0.0,
            }
        finally:
            # Clean up temp file
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
    
    async def _synthesize(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Synthesize text to speech using Piper or fallback"""
        text = input_data.get("text", "")
        voice = input_data.get("voice", self.piper_voice_name)
        output_format = input_data.get("format", "wav")
        
        if not text:
            return {
                "status": "failed",
                "error": "No text provided for synthesis",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": 0.0,
            }
        
        # Load TTS if not already loaded
        if not await self._load_piper():
            return {
                "status": "failed",
                "error": "TTS engine not available",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": 0.0,
            }
        
        try:
            import subprocess
            import uuid
            
            # Generate unique filename
            audio_id = str(uuid.uuid4())[:8]
            output_path = AUDIO_DIR / f"tts_{audio_id}.{output_format}"
            
            print(f"🔊 Synthesizing: '{text[:50]}...'")
            
            # Use appropriate TTS engine
            if self.piper_voice == "espeak":
                # espeak-ng fallback
                cmd = [
                    "espeak-ng",
                    "-w", str(output_path),
                    text
                ]
            else:
                # Piper TTS
                cmd = [
                    "piper",
                    "--model", voice,
                    "--output_file", str(output_path)
                ]
            
            loop = asyncio.get_event_loop()
            
            if self.piper_voice == "espeak":
                result = await loop.run_in_executor(
                    None,
                    lambda: subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                )
            else:
                # Piper reads from stdin
                result = await loop.run_in_executor(
                    None,
                    lambda: subprocess.run(
                        cmd,
                        input=text,
                        capture_output=True,
                        text=True,
                        timeout=60
                    )
                )
            
            if result.returncode != 0:
                raise Exception(f"TTS failed: {result.stderr}")
            
            # Read the generated audio file
            if output_path.exists():
                with open(output_path, "rb") as f:
                    audio_bytes = f.read()
                
                audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
                audio_size = len(audio_bytes)
                
                print(f"✅ Synthesized audio: {audio_size} bytes")
                
                return {
                    "status": "success",
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "confidence": 0.9,
                    "output_data": {
                        "audio_base64": audio_base64,
                        "audio_path": str(output_path),
                        "format": output_format,
                        "size": audio_size,
                        "text": text,
                        "voice": voice if self.piper_voice != "espeak" else "espeak-ng",
                    }
                }
            else:
                raise Exception("Audio file was not created")
        
        except Exception as e:
            print(f"❌ Synthesis failed: {e}")
            return {
                "status": "failed",
                "error": str(e),
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "confidence": 0.0,
            }
    
    async def check_health(self) -> Dict[str, Any]:
        """Override health check to include voice-specific status"""
        base_health = await super().check_health()
        base_health.update({
            "whisper_loaded": self.whisper_loaded,
            "piper_loaded": self.piper_loaded,
            "whisper_model": self.whisper_model_name,
            "piper_voice": self.piper_voice_name if self.piper_voice != "espeak" else "espeak-ng (fallback)",
        })
        return base_health
    
    def get_additional_capabilities(self) -> Dict[str, Any]:
        """Report voice-specific capabilities"""
        return {
            "whisper_model": self.whisper_model_name,
            "piper_voice": self.piper_voice_name,
            "supported_audio_formats": ["wav", "mp3", "ogg", "flac", "m4a"],
            "supported_languages": "auto-detect or specify ISO code",
        }


async def main():
    worker = VoiceWorker()
    await worker.start()


if __name__ == "__main__":
    asyncio.run(main())
