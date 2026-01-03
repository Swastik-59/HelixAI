"""Vision API routes for image upload and management"""
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import List, Optional
import os
import hashlib
from datetime import datetime
from pathlib import Path

from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import Image
from config.settings import settings

router = APIRouter(prefix="/api/v1/vision", tags=["vision"])

# Image storage directory - use configured persistent directory
IMAGES_DIR = Path(settings.data_dir) / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

async def get_db():
    """Database dependency"""
    async with AsyncSessionLocal() as session:
        yield session


def get_image_hash(content: bytes) -> str:
    """Generate MD5 hash for image content"""
    return hashlib.md5(content).hexdigest()


@router.post("/upload")
async def upload_image(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    """Upload an image for vision analysis"""
    try:
        # Read file content
        content = await file.read()
        
        # Validate file type
        allowed_types = ["image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp"]
        if file.content_type not in allowed_types:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid file type: {file.content_type}. Allowed: {allowed_types}"
            )
        
        # Generate hash for deduplication
        file_hash = get_image_hash(content)
        
        # Check if image already exists
        result = await db.execute(
            select(Image).where(Image.id == file_hash)
        )
        existing_image = result.scalar_one_or_none()
        
        if existing_image:
            print(f"📷 Image already exists: {existing_image.filename}")
            return {
                "id": existing_image.id,
                "filename": existing_image.filename,
                "path": existing_image.path,
                "size": existing_image.size,
                "content_type": existing_image.content_type,
                "created_at": existing_image.created_at.isoformat(),
                "already_exists": True
            }
        
        # Save file to disk
        file_extension = Path(file.filename).suffix or ".jpg"
        file_path = IMAGES_DIR / f"{file_hash}{file_extension}"
        
        with open(file_path, "wb") as f:
            f.write(content)
        
        # Save metadata to database
        image = Image(
            id=file_hash,
            filename=file.filename,
            path=str(file_path),
            size=len(content),
            content_type=file.content_type
        )
        
        db.add(image)
        await db.commit()
        await db.refresh(image)
        
        print(f"✅ Image uploaded: {file.filename} ({len(content)} bytes)")
        
        return {
            "id": image.id,
            "filename": image.filename,
            "path": image.path,
            "size": image.size,
            "content_type": image.content_type,
            "created_at": image.created_at.isoformat(),
            "already_exists": False
        }
    
    except Exception as e:
        print(f"❌ Image upload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/images")
async def list_images(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """List all uploaded images"""
    try:
        result = await db.execute(
            select(Image)
            .order_by(Image.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        images = result.scalars().all()
        
        return {
            "images": [
                {
                    "id": img.id,
                    "filename": img.filename,
                    "path": img.path,
                    "size": img.size,
                    "content_type": img.content_type,
                    "created_at": img.created_at.isoformat()
                }
                for img in images
            ],
            "count": len(images)
        }
    
    except Exception as e:
        print(f"❌ Failed to list images: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/images/{image_id}")
async def get_image(
    image_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get image metadata"""
    try:
        result = await db.execute(
            select(Image).where(Image.id == image_id)
        )
        image = result.scalar_one_or_none()
        
        if not image:
            raise HTTPException(status_code=404, detail="Image not found")
        
        return {
            "id": image.id,
            "filename": image.filename,
            "path": image.path,
            "size": image.size,
            "content_type": image.content_type,
            "created_at": image.created_at.isoformat()
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Failed to get image: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/images/{image_id}")
async def delete_image(
    image_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Delete an image"""
    try:
        # Get image
        result = await db.execute(
            select(Image).where(Image.id == image_id)
        )
        image = result.scalar_one_or_none()
        
        if not image:
            raise HTTPException(status_code=404, detail="Image not found")
        
        # Delete file from disk
        file_path = Path(image.path)
        if file_path.exists():
            file_path.unlink()
        
        # Delete from database
        await db.execute(
            delete(Image).where(Image.id == image_id)
        )
        await db.commit()
        
        print(f"🗑️ Image deleted: {image.filename}")
        
        return {"message": "Image deleted successfully", "id": image_id}
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Failed to delete image: {e}")
        raise HTTPException(status_code=500, detail=str(e))
