"""Voice API routes for speech-to-text and text-to-speech"""
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, BackgroundTasks
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, desc
from typing import List, Optional
from pydantic import BaseModel
import os
import uuid
import hashlib
import base64
from datetime import datetime
from pathlib import Path
import io

from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import AudioRecording
from config.settings import settings

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])

# Audio storage directory - use configured persistent directory
AUDIO_DIR = Path(settings.data_dir) / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

# Allowed audio types
ALLOWED_AUDIO_TYPES = [
    "audio/wav", "audio/wave", "audio/x-wav",
    "audio/mp3", "audio/mpeg",
    "audio/ogg", "audio/opus",
    "audio/flac", "audio/x-flac",
    "audio/m4a", "audio/mp4",
    "audio/webm",
]


async def get_db():
    """Database dependency"""
    async with AsyncSessionLocal() as session:
        yield session


def get_audio_hash(content: bytes) -> str:
    """Generate MD5 hash for audio content"""
    return hashlib.md5(content).hexdigest()


class TranscribeRequest(BaseModel):
    """Request body for transcription with base64 audio"""
    audio_base64: str
    language: Optional[str] = None
    format: Optional[str] = "wav"


class SynthesizeRequest(BaseModel):
    """Request body for TTS synthesis"""
    text: str
    voice: Optional[str] = None
    format: Optional[str] = "wav"
    save: Optional[bool] = False  # Whether to save to database


class TranscribeResponse(BaseModel):
    """Response from transcription"""
    text: str
    language: str
    duration: float
    segments: List[dict] = []
    audio_id: Optional[str] = None


class SynthesizeResponse(BaseModel):
    """Response from synthesis"""
    audio_base64: str
    format: str
    size: int
    text: str
    voice: str
    audio_id: Optional[str] = None


@router.post("/upload")
async def upload_audio(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    """Upload an audio file for storage and later transcription"""
    try:
        # Read file content
        content = await file.read()
        
        # Validate file type
        if file.content_type not in ALLOWED_AUDIO_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid audio type: {file.content_type}. Allowed: wav, mp3, ogg, flac, m4a, webm"
            )
        
        # Generate hash for deduplication
        file_hash = get_audio_hash(content)
        
        # Check if audio already exists
        result = await db.execute(
            select(AudioRecording).where(AudioRecording.id == file_hash)
        )
        existing = result.scalar_one_or_none()
        
        if existing:
            print(f"🎵 Audio already exists: {existing.filename}")
            return {
                "id": existing.id,
                "filename": existing.filename,
                "path": existing.path,
                "size": existing.size,
                "content_type": existing.content_type,
                "duration": existing.duration,
                "created_at": existing.created_at.isoformat(),
                "already_exists": True
            }
        
        # Save file to disk
        file_extension = Path(file.filename).suffix or ".wav"
        file_path = AUDIO_DIR / f"{file_hash}{file_extension}"
        
        with open(file_path, "wb") as f:
            f.write(content)
        
        # Get audio duration (optional)
        duration = await _get_audio_duration(str(file_path))
        
        # Save metadata to database
        audio = AudioRecording(
            id=file_hash,
            filename=file.filename,
            path=str(file_path),
            size=len(content),
            content_type=file.content_type,
            duration=duration,
        )
        
        db.add(audio)
        await db.commit()
        await db.refresh(audio)
        
        print(f"✅ Audio uploaded: {file.filename} ({len(content)} bytes, {duration:.1f}s)")
        
        return {
            "id": audio.id,
            "filename": audio.filename,
            "path": audio.path,
            "size": audio.size,
            "content_type": audio.content_type,
            "duration": audio.duration,
            "created_at": audio.created_at.isoformat(),
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Audio upload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe_audio(
    request: TranscribeRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db)
):
    """
    Transcribe audio to text using Whisper.
    
    Accepts base64-encoded audio data.
    """
    try:
        # Decode audio
        try:
            audio_bytes = base64.b64decode(request.audio_base64)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid base64 audio data")
        
        # Save temporarily for processing
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=f".{request.format}", delete=False) as f:
            f.write(audio_bytes)
            temp_path = f.name
        
        try:
            # Import whisper and transcribe
            import whisper
            
            # Load model (cached after first load)
            model_name = os.getenv("WHISPER_MODEL", "base")
            model = whisper.load_model(model_name)
            
            # Transcribe
            result = model.transcribe(
                temp_path,
                language=request.language,
                fp16=False
            )
            
            text = result.get("text", "").strip()
            language = result.get("language", "unknown")
            segments = result.get("segments", [])
            duration = segments[-1]["end"] if segments else 0
            
            # Generate audio ID if saving
            audio_id = None
            file_hash = get_audio_hash(audio_bytes)
            
            # Check if we should save
            existing = await db.execute(
                select(AudioRecording).where(AudioRecording.id == file_hash)
            )
            if existing.scalar_one_or_none():
                audio_id = file_hash
            
            return TranscribeResponse(
                text=text,
                language=language,
                duration=duration,
                segments=[
                    {"start": s["start"], "end": s["end"], "text": s["text"]}
                    for s in segments[:20]
                ],
                audio_id=audio_id
            )
        
        finally:
            # Clean up temp file
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    
    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(
            status_code=503,
            detail="Whisper not installed. Install with: pip install openai-whisper"
        )
    except Exception as e:
        print(f"❌ Transcription failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/transcribe/file")
async def transcribe_audio_file(
    file: UploadFile = File(...),
    language: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    Transcribe an uploaded audio file to text.
    
    Accepts audio file upload directly.
    """
    try:
        # Validate file type
        if file.content_type not in ALLOWED_AUDIO_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid audio type: {file.content_type}"
            )
        
        content = await file.read()
        
        # Save temporarily for processing
        import tempfile
        ext = Path(file.filename).suffix or ".wav"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(content)
            temp_path = f.name
        
        try:
            import whisper
            
            model_name = os.getenv("WHISPER_MODEL", "base")
            model = whisper.load_model(model_name)
            
            result = model.transcribe(
                temp_path,
                language=language,
                fp16=False
            )
            
            text = result.get("text", "").strip()
            detected_language = result.get("language", "unknown")
            segments = result.get("segments", [])
            duration = segments[-1]["end"] if segments else 0
            
            return {
                "text": text,
                "language": detected_language,
                "duration": duration,
                "filename": file.filename,
                "segments": [
                    {"start": s["start"], "end": s["end"], "text": s["text"]}
                    for s in segments[:20]
                ],
            }
        
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    
    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(
            status_code=503,
            detail="Whisper not installed. Install with: pip install openai-whisper"
        )
    except Exception as e:
        print(f"❌ Transcription failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/synthesize")
async def synthesize_speech(
    request: SynthesizeRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Synthesize text to speech.
    
    Uses Piper TTS (local) or espeak-ng as fallback.
    Returns base64-encoded audio.
    """
    try:
        if not request.text or not request.text.strip():
            raise HTTPException(status_code=400, detail="No text provided")
        
        text = request.text.strip()
        
        # Check available TTS engine
        import subprocess
        
        # Try Piper first
        piper_available = subprocess.run(
            ["which", "piper"],
            capture_output=True
        ).returncode == 0
        
        # Fallback to espeak-ng
        espeak_available = subprocess.run(
            ["which", "espeak-ng"],
            capture_output=True
        ).returncode == 0
        
        if not piper_available and not espeak_available:
            raise HTTPException(
                status_code=503,
                detail="No TTS engine available. Install piper-tts or espeak-ng"
            )
        
        # Generate output file
        audio_id = str(uuid.uuid4())[:8]
        output_path = AUDIO_DIR / f"tts_{audio_id}.{request.format}"
        
        voice_used = request.voice or "default"
        
        # Use espeak-ng if specifically requested OR if it's the fallback voice
        use_espeak = (request.voice and request.voice.lower() in ["espeak-ng", "espeak", "default"]) or \
                     (not request.voice and not piper_available and espeak_available)
        
        if piper_available and request.voice and not use_espeak:
            # Use Piper TTS
            cmd = ["piper", "--model", request.voice, "--output_file", str(output_path)]
            result = subprocess.run(
                cmd,
                input=text,
                capture_output=True,
                text=True,
                timeout=60
            )
            voice_used = request.voice
        elif espeak_available:
            # Use espeak-ng
            cmd = ["espeak-ng", "-w", str(output_path), text]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            voice_used = "espeak-ng"
        else:
            raise HTTPException(
                status_code=503,
                detail="No TTS engine available. Install piper-tts or espeak-ng"
            )
        
        if result.returncode != 0:
            raise Exception(f"TTS failed: {result.stderr}")
        
        # Read generated audio
        if not output_path.exists():
            raise Exception("Audio file was not created")
        
        with open(output_path, "rb") as f:
            audio_bytes = f.read()
        
        audio_base64 = base64.b64encode(audio_bytes).decode("utf-8")
        
        # Optionally save to database
        saved_id = None
        if request.save:
            file_hash = get_audio_hash(audio_bytes)
            audio = AudioRecording(
                id=file_hash,
                filename=f"tts_{audio_id}.{request.format}",
                path=str(output_path),
                size=len(audio_bytes),
                content_type=f"audio/{request.format}",
                transcription=text,
                is_synthesized=True,
            )
            db.add(audio)
            await db.commit()
            saved_id = file_hash
        else:
            # Clean up if not saving
            output_path.unlink(missing_ok=True)
        
        return {
            "audio_base64": audio_base64,
            "format": request.format,
            "size": len(audio_bytes),
            "text": text,
            "voice": voice_used,
            "audio_id": saved_id,
        }
    
    except HTTPException:
        raise
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="TTS synthesis timed out")
    except Exception as e:
        print(f"❌ Synthesis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/synthesize/stream")
async def synthesize_speech_stream(
    text: str,
    voice: Optional[str] = None,
    format: str = "wav"
):
    """
    Stream synthesized speech audio.
    
    Returns audio as streaming response.
    """
    try:
        if not text or not text.strip():
            raise HTTPException(status_code=400, detail="No text provided")
        
        import subprocess
        import tempfile
        
        # Check TTS availability
        piper_available = subprocess.run(
            ["which", "piper"],
            capture_output=True
        ).returncode == 0
        
        espeak_available = subprocess.run(
            ["which", "espeak-ng"],
            capture_output=True
        ).returncode == 0
        
        if not piper_available and not espeak_available:
            raise HTTPException(status_code=503, detail="No TTS engine available")
        
        # Create temp file for output
        with tempfile.NamedTemporaryFile(suffix=f".{format}", delete=False) as f:
            output_path = f.name
        
        try:
            if piper_available and voice:
                cmd = ["piper", "--model", voice, "--output_file", output_path]
                subprocess.run(cmd, input=text, text=True, timeout=60)
            else:
                cmd = ["espeak-ng", "-w", output_path, text]
                subprocess.run(cmd, timeout=30)
            
            # Stream the file
            def iterfile():
                with open(output_path, "rb") as f:
                    yield from f
                os.unlink(output_path)
            
            media_type = f"audio/{format}"
            if format == "wav":
                media_type = "audio/wav"
            elif format == "mp3":
                media_type = "audio/mpeg"
            
            return StreamingResponse(
                iterfile(),
                media_type=media_type,
                headers={
                    "Content-Disposition": f"attachment; filename=speech.{format}"
                }
            )
        
        except Exception as e:
            if os.path.exists(output_path):
                os.unlink(output_path)
            raise e
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/recordings")
async def list_recordings(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """List all stored audio recordings"""
    try:
        result = await db.execute(
            select(AudioRecording)
            .order_by(desc(AudioRecording.created_at))
            .limit(limit)
            .offset(offset)
        )
        recordings = result.scalars().all()
        
        return {
            "recordings": [r.to_dict() for r in recordings],
            "count": len(recordings),
            "limit": limit,
            "offset": offset,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/recordings/{audio_id}")
async def get_recording(
    audio_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get a specific audio recording metadata"""
    result = await db.execute(
        select(AudioRecording).where(AudioRecording.id == audio_id)
    )
    recording = result.scalar_one_or_none()
    
    if not recording:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    return recording.to_dict()


@router.get("/recordings/{audio_id}/audio")
async def get_recording_audio(
    audio_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get the actual audio file for a recording"""
    result = await db.execute(
        select(AudioRecording).where(AudioRecording.id == audio_id)
    )
    recording = result.scalar_one_or_none()
    
    if not recording:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    if not os.path.exists(recording.path):
        raise HTTPException(status_code=404, detail="Audio file not found on disk")
    
    def iterfile():
        with open(recording.path, "rb") as f:
            yield from f
    
    return StreamingResponse(
        iterfile(),
        media_type=recording.content_type or "audio/wav",
        headers={
            "Content-Disposition": f"attachment; filename={recording.filename}"
        }
    )


@router.delete("/recordings/{audio_id}")
async def delete_recording(
    audio_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Delete an audio recording"""
    result = await db.execute(
        select(AudioRecording).where(AudioRecording.id == audio_id)
    )
    recording = result.scalar_one_or_none()
    
    if not recording:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    # Delete file from disk
    if os.path.exists(recording.path):
        os.unlink(recording.path)
    
    # Delete from database
    await db.execute(
        delete(AudioRecording).where(AudioRecording.id == audio_id)
    )
    await db.commit()
    
    return {"status": "deleted", "id": audio_id}


@router.get("/voices")
async def list_available_voices():
    """List available TTS voices"""
    import subprocess
    
    voices = []
    
    # Check Piper voices
    piper_result = subprocess.run(
        ["which", "piper"],
        capture_output=True
    )
    
    if piper_result.returncode == 0:
        # Piper is available
        voices.append({
            "engine": "piper",
            "id": "en_US-lessac-medium",
            "name": "Lessac (US English)",
            "language": "en-US",
            "description": "High quality neural TTS voice"
        })
        voices.append({
            "engine": "piper",
            "id": "en_US-ryan-medium",
            "name": "Ryan (US English)",
            "language": "en-US",
            "description": "Male neural TTS voice"
        })
        voices.append({
            "engine": "piper",
            "id": "en_GB-alan-medium",
            "name": "Alan (British English)",
            "language": "en-GB",
            "description": "British male neural TTS voice"
        })
    
    # Check espeak-ng
    espeak_result = subprocess.run(
        ["which", "espeak-ng"],
        capture_output=True
    )
    
    if espeak_result.returncode == 0:
        voices.append({
            "engine": "espeak-ng",
            "id": "default",
            "name": "Default (espeak-ng)",
            "language": "en",
            "description": "Fallback TTS voice"
        })
    
    return {
        "voices": voices,
        "piper_available": piper_result.returncode == 0,
        "espeak_available": espeak_result.returncode == 0,
    }


@router.get("/models")
async def list_whisper_models():
    """List available Whisper models"""
    models = [
        {
            "id": "tiny",
            "name": "Tiny",
            "size": "39M parameters",
            "vram": "~1GB",
            "speed": "~32x realtime",
            "description": "Fastest, lowest accuracy"
        },
        {
            "id": "base",
            "name": "Base",
            "size": "74M parameters",
            "vram": "~1GB",
            "speed": "~16x realtime",
            "description": "Good balance for most uses (default)"
        },
        {
            "id": "small",
            "name": "Small",
            "size": "244M parameters",
            "vram": "~2GB",
            "speed": "~6x realtime",
            "description": "Better accuracy, moderate speed"
        },
        {
            "id": "medium",
            "name": "Medium",
            "size": "769M parameters",
            "vram": "~5GB",
            "speed": "~2x realtime",
            "description": "High accuracy"
        },
        {
            "id": "large",
            "name": "Large",
            "size": "1550M parameters",
            "vram": "~10GB",
            "speed": "~1x realtime",
            "description": "Highest accuracy, requires significant VRAM"
        },
    ]
    
    current_model = os.getenv("WHISPER_MODEL", "base")
    
    return {
        "models": models,
        "current_model": current_model,
    }


async def _get_audio_duration(file_path: str) -> float:
    """Get audio file duration in seconds"""
    try:
        import subprocess
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", file_path],
            capture_output=True,
            text=True,
            timeout=10
        )
        if result.returncode == 0:
            return float(result.stdout.strip())
    except Exception:
        pass
    return 0.0
