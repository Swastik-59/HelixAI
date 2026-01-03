"""
RAG API Routes - File Upload and Document Management

Handles:
- File upload and ingestion into vector store
- Document listing and deletion
- RAG search (used internally by chat)
"""

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, Query
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
import os
import uuid
import hashlib
import io
from datetime import datetime

try:
    import PyPDF2
    PDF_SUPPORT = True
except ImportError:
    PDF_SUPPORT = False

try:
    import docx
    DOCX_SUPPORT = True
except ImportError:
    DOCX_SUPPORT = False

from orchestrator.db.database import get_db
from orchestrator.db.models import Document as DocumentModel
from sqlalchemy import select, delete

router = APIRouter(prefix="/rag", tags=["rag"])

# In-memory document store (fallback when Qdrant not available)
# In production, this would always use Qdrant
DOCUMENTS_STORE: Dict[str, Dict[str, Any]] = {}
CHUNKS_STORE: Dict[str, List[Dict[str, Any]]] = {}

# Track if we've loaded from database
_LOADED_FROM_DB = False

# Upload directory
UPLOAD_DIR = "/tmp/helixai_uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Qdrant connection state (set by worker or startup)
QDRANT_CONNECTED = False
EMBEDDING_MODEL = "all-MiniLM-L6-v2"


# ==================== Startup: Load Documents ====================

async def load_documents_from_db(db: AsyncSession):
    """Load documents from PostgreSQL on startup"""
    global _LOADED_FROM_DB, DOCUMENTS_STORE, CHUNKS_STORE
    
    if _LOADED_FROM_DB:
        return
    
    try:
        result = await db.execute(select(DocumentModel))
        docs = result.scalars().all()
        
        for doc in docs:
            # Restore to in-memory store
            DOCUMENTS_STORE[doc.id] = {
                "id": doc.id,
                "filename": doc.filename,
                "collection": doc.collection,
                "content": doc.content,
                "file_path": doc.file_path,
                "content_type": doc.content_type,
                "size": doc.size,
                "chunks_count": doc.chunks_count,
                "uploaded_at": doc.created_at.isoformat() if doc.created_at else None,
                "stored_in_qdrant": bool(doc.stored_in_qdrant),
            }
            
            # Re-chunk content if available
            if doc.content:
                chunks = chunk_text(doc.content, doc.id, doc.filename)
                CHUNKS_STORE[doc.id] = chunks
        
        _LOADED_FROM_DB = True
        print(f"✅ Loaded {len(docs)} documents from database")
        
    except Exception as e:
        print(f"⚠️ Failed to load documents from database: {e}")


# ==================== Health Endpoint ====================

@router.get("/debug")
async def rag_debug():
    """Debug endpoint to see what's stored"""
    docs_summary = {}
    for doc_id, doc_info in DOCUMENTS_STORE.items():
        docs_summary[doc_id] = {
            "filename": doc_info.get("filename"),
            "collection": doc_info.get("collection"),
            "chunks_count": doc_info.get("chunks_count", 0),
        }
    
    chunks_summary = {}
    for doc_id, chunks in CHUNKS_STORE.items():
        if chunks:
            chunks_summary[doc_id] = {
                "count": len(chunks),
                "first_chunk_preview": chunks[0].get("text", "")[:200] if chunks else "",
            }
    
    return {
        "documents": docs_summary,
        "chunks": chunks_summary,
    }

@router.get("/health")
async def rag_health():
    """Get RAG system health status"""
    doc_count = len(DOCUMENTS_STORE)
    chunk_count = sum(len(chunks) for chunks in CHUNKS_STORE.values())
    
    return {
        "status": "ok",
        "qdrant_connected": QDRANT_CONNECTED,
        "embedding_model": EMBEDDING_MODEL,
        "collections": ["default"],
        "document_count": doc_count,
        "chunk_count": chunk_count,
        "storage_mode": "qdrant" if QDRANT_CONNECTED else "memory"
    }


class DocumentInfo(BaseModel):
    id: str
    filename: str
    size: int
    content_type: str
    chunks: int
    uploaded_at: str


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5
    collection: str = "default"


class SearchResult(BaseModel):
    text: str
    score: float
    doc_id: str
    filename: str


class TextUploadRequest(BaseModel):
    content: str
    filename: str
    metadata: Optional[Dict[str, Any]] = None


# ==================== Content Upload ====================

@router.post("/upload")
async def upload_content(request: TextUploadRequest, db: AsyncSession = Depends(get_db)):
    """
    Upload text content for RAG.
    
    Content is chunked and stored for semantic search.
    """
    # Load existing documents on first upload
    await load_documents_from_db(db)
    
    try:
        content_str = request.content
        filename = request.filename
        
        # Generate document ID
        doc_id = hashlib.md5(f"{filename}_{datetime.utcnow().isoformat()}".encode()).hexdigest()
        
        # Chunk the content
        chunks = chunk_text(content_str, doc_id, filename)
        
        # Store in memory and PostgreSQL
        await store_document(
            doc_id=doc_id,
            filename=filename,
            content=content_str,
            chunks=chunks,
            collection="default",
            file_path="",
            content_type="text/plain",
            size=len(content_str),
            db=db,
        )
        
        return {
            "status": "success",
            "document_id": doc_id,
            "chunks_created": len(chunks),
            "filename": filename
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")
        
        # Chunk the content
        chunks = chunk_text(content_str, doc_id, filename)
        
        # Store in memory
        DOCUMENTS_STORE[doc_id] = {
            "filename": filename,
            "size": len(content_str),
            "content_type": "text/plain",
            "chunks_count": len(chunks),
            "uploaded_at": datetime.utcnow().isoformat(),
            "collection": "default",
            "metadata": request.metadata or {}
        }
        
        CHUNKS_STORE[doc_id] = chunks
        
        return {
            "status": "success",
            "document_id": doc_id,
            "chunks_created": len(chunks),
            "filename": filename
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


# ==================== File Upload ====================

def extract_text_from_pdf(content: bytes) -> str:
    """Extract text from PDF bytes"""
    if not PDF_SUPPORT:
        raise ValueError("PDF support not available. Install PyPDF2: pip install PyPDF2")
    
    text_parts = []
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(content))
        for page in pdf_reader.pages:
            try:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
            except Exception:
                # Skip pages that fail to extract
                continue
        
        if not text_parts:
            raise ValueError("Could not extract any text from PDF. The PDF might be scanned/image-only.")
            
    except Exception as e:
        raise ValueError(f"Failed to parse PDF: {str(e)}")
    
    return "\n\n".join(text_parts)


def extract_text_from_docx(content: bytes) -> str:
    """Extract text from DOCX bytes"""
    if not DOCX_SUPPORT:
        raise ValueError("DOCX support not available. Install python-docx: pip install python-docx")
    
    try:
        doc = docx.Document(io.BytesIO(content))
        return "\n\n".join([para.text for para in doc.paragraphs if para.text.strip()])
    except Exception as e:
        raise ValueError(f"Failed to parse DOCX: {str(e)}")


@router.post("/upload/files")
async def upload_files(
    files: List[UploadFile] = File(...),
    collection: str = Query(default="default"),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload files for RAG.
    
    Accepts ANY file type. Special handling for:
    - PDF files (extracted with PyPDF2)
    - DOCX files (extracted with python-docx)
    - All other files treated as text
    
    No size limits enforced.
    """
    # Load existing documents on first upload
    await load_documents_from_db(db)
    
    results = []
    
    for file in files:
        try:
            ext = os.path.splitext(file.filename)[1].lower()
            
            # Read file content (no size limit)
            content = await file.read()
            
            # Extract text based on file type
            if ext == '.pdf':
                content_str = extract_text_from_pdf(content)
            elif ext == '.docx':
                content_str = extract_text_from_docx(content)
            else:
                # Try to decode as text
                content_str = content.decode('utf-8', errors='ignore')
            
            # Generate document ID
            doc_id = hashlib.md5(f"{file.filename}_{datetime.utcnow().isoformat()}".encode()).hexdigest()
            
            # Save file to disk
            file_path = os.path.join(UPLOAD_DIR, f"{doc_id}_{file.filename}")
            with open(file_path, 'wb') as f:
                f.write(content)
            
            # Chunk the content
            chunks = chunk_text(content_str, doc_id, file.filename)
            
            # Store in PostgreSQL and memory
            stored = await store_document(
                doc_id=doc_id,
                filename=file.filename,
                content=content_str,
                chunks=chunks,
                collection=collection,
                file_path=file_path,
                content_type=file.content_type or "text/plain",
                size=len(content),
                db=db,
            )
            stored = await store_document(
                doc_id=doc_id,
                filename=file.filename,
                content=content_str,
                chunks=chunks,
                collection=collection,
                file_path=file_path,
                content_type=file.content_type or "text/plain",
                size=len(content)
            )
            
            results.append({
                "filename": file.filename,
                "status": "success",
                "doc_id": doc_id,
                "chunks": len(chunks),
                "size": len(content)
            })
            
        except Exception as e:
            results.append({
                "filename": file.filename,
                "status": "error",
                "error": str(e)
            })
    
    return {
        "uploaded": len([r for r in results if r["status"] == "success"]),
        "failed": len([r for r in results if r["status"] == "error"]),
        "results": results
    }


@router.get("/documents")
async def list_documents(collection: str = "default", db: AsyncSession = Depends(get_db)):
    """List all uploaded documents from PostgreSQL"""
    # Load from database if needed
    await load_documents_from_db(db)
    
    # Also fetch fresh from database
    result = await db.execute(
        select(DocumentModel).where(DocumentModel.collection == collection).order_by(DocumentModel.created_at.desc())
    )
    db_docs = result.scalars().all()
    
    docs = []
    for doc in db_docs:
        docs.append({
            "id": doc.id,
            "filename": doc.filename,
            "chunk_count": doc.chunks_count,
            "size": doc.size,
            "content_type": doc.content_type,
            "stored_in_qdrant": bool(doc.stored_in_qdrant),
            "created_at": doc.created_at.isoformat() if doc.created_at else "",
            "uploaded_at": doc.created_at.isoformat() if doc.created_at else "",
        })
    
    return {"documents": docs, "total": len(docs)}


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str, db: AsyncSession = Depends(get_db)):
    """Get document details with preview"""
    # Load from database if needed
    await load_documents_from_db(db)
    
    # Fetch from database
    result = await db.execute(
        select(DocumentModel).where(DocumentModel.id == doc_id)
    )
    doc = result.scalar_one_or_none()
    
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    # Get preview (first 500 characters)
    preview = doc.content[:500] if doc.content else ""
    if len(doc.content or "") > 500:
        preview += "..."
    
    # Get chunks for this document
    chunks_preview = []
    if doc_id in CHUNKS_STORE:
        chunks_preview = [
            {
                "index": i,
                "text": chunk["text"][:200] + ("..." if len(chunk["text"]) > 200 else "")
            }
            for i, chunk in enumerate(CHUNKS_STORE[doc_id][:5])  # First 5 chunks only
        ]
    
    return {
        "id": doc.id,
        "filename": doc.filename,
        "collection": doc.collection,
        "content_type": doc.content_type,
        "size": doc.size,
        "chunks_count": doc.chunks_count,
        "stored_in_qdrant": bool(doc.stored_in_qdrant),
        "created_at": doc.created_at.isoformat() if doc.created_at else "",
        "preview": preview,
        "chunks_preview": chunks_preview,
    }


@router.get("/documents/count")
async def count_documents(collection: str = "default"):
    """Get count of documents in a collection"""
    count = sum(1 for doc in DOCUMENTS_STORE.values() if doc.get("collection") == collection)
    return {"collection": collection, "count": count}


@router.delete("/documents/{doc_id}")
async def delete_document(doc_id: str, db: AsyncSession = Depends(get_db)):
    """Delete a document and its chunks from PostgreSQL and memory"""
    # Delete from PostgreSQL
    result = await db.execute(
        select(DocumentModel).where(DocumentModel.id == doc_id)
    )
    doc = result.scalar_one_or_none()
    
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    await db.execute(
        delete(DocumentModel).where(DocumentModel.id == doc_id)
    )
    await db.commit()
    
    # Remove from memory
    doc_info = DOCUMENTS_STORE.pop(doc_id, None)
    
    # Remove chunks
    if doc_id in CHUNKS_STORE:
        del CHUNKS_STORE[doc_id]
    
    # Remove file
    if os.path.exists(doc_info.get("file_path", "")):
        os.remove(doc_info["file_path"])
    
    return {"status": "deleted", "document_id": doc_id}


@router.post("/search")
async def search_documents(request: SearchRequest):
    """
    Search documents using semantic similarity.
    Returns relevant chunks for the query.
    """
    results = await search_chunks(
        query=request.query,
        top_k=request.top_k,
        collection=request.collection
    )
    
    # Transform results to match frontend expectations
    formatted_results = [
        {
            "content": r.get("text", ""),
            "score": r.get("score", 0.0),
            "metadata": {
                "doc_id": r.get("doc_id", ""),
                "filename": r.get("filename", ""),
                "chunk_index": r.get("chunk_index", 0)
            }
        }
        for r in results
    ]
    
    return {
        "query": request.query,
        "results": formatted_results,
        "total_results": len(formatted_results)
    }


# ==================== Helper Functions ====================

def chunk_text(
    text: str,
    doc_id: str,
    filename: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50
) -> List[Dict[str, Any]]:
    """Split text into overlapping chunks"""
    chunks = []
    
    # Split by paragraphs first, then by size
    paragraphs = text.split('\n\n')
    current_chunk = ""
    
    for para in paragraphs:
        if len(current_chunk) + len(para) < chunk_size:
            current_chunk += para + "\n\n"
        else:
            if current_chunk.strip():
                chunks.append({
                    "id": f"{doc_id}_{len(chunks)}",
                    "text": current_chunk.strip(),
                    "doc_id": doc_id,
                    "filename": filename,
                    "chunk_index": len(chunks)
                })
            current_chunk = para + "\n\n"
    
    # Add remaining content
    if current_chunk.strip():
        chunks.append({
            "id": f"{doc_id}_{len(chunks)}",
            "text": current_chunk.strip(),
            "doc_id": doc_id,
            "filename": filename,
            "chunk_index": len(chunks)
        })
    
    # If no chunks created (single block of text), chunk by size
    if not chunks and text.strip():
        words = text.split()
        for i in range(0, len(words), chunk_size - chunk_overlap):
            chunk_words = words[i:i + chunk_size]
            chunk_text = " ".join(chunk_words)
            chunks.append({
                "id": f"{doc_id}_{len(chunks)}",
                "text": chunk_text,
                "doc_id": doc_id,
                "filename": filename,
                "chunk_index": len(chunks)
            })
    
    return chunks


async def store_document(
    doc_id: str,
    filename: str,
    content: str,
    chunks: List[Dict[str, Any]],
    collection: str,
    file_path: str,
    content_type: str,
    size: int,
    db: AsyncSession = None
) -> bool:
    """Store document and its chunks in PostgreSQL and Qdrant"""
    
    # Store document metadata in PostgreSQL
    if db:
        try:
            doc_model = DocumentModel(
                id=doc_id,
                filename=filename,
                collection=collection,
                content=content,
                file_path=file_path,
                content_type=content_type,
                size=size,
                chunks_count=len(chunks),
                stored_in_qdrant=0  # Will update after Qdrant storage
            )
            db.add(doc_model)
            await db.commit()
            print(f"✅ Saved document {filename} to PostgreSQL")
        except Exception as e:
            print(f"⚠️ Failed to save to PostgreSQL: {e}")
            await db.rollback()
    
    # Store in memory
    DOCUMENTS_STORE[doc_id] = {
        "id": doc_id,
        "filename": filename,
        "content": content,
        "collection": collection,
        "file_path": file_path,
        "content_type": content_type,
        "size": size,
        "chunks_count": len(chunks),
        "uploaded_at": datetime.utcnow().isoformat()
    }
    
    # Store chunks in memory
    CHUNKS_STORE[doc_id] = chunks
    
    # Try to use Qdrant if available
    qdrant_success = False
    try:
        from workers.rag_worker.embedder import Embedder
        from workers.rag_worker.vector_store import VectorStore
        
        embedder = Embedder()
        vector_store = VectorStore()
        
        # Generate embeddings
        texts = [c["text"] for c in chunks]
        embeddings = embedder.embed_batch(texts)
        
        # Store in vector database
        vector_store.add_vectors(
            vectors=embeddings,
            payloads=chunks,
            collection=collection
        )
        
        qdrant_success = True
        print(f"✅ Stored {len(chunks)} chunks in Qdrant")
        
        # Update PostgreSQL to mark as stored in Qdrant
        if db and qdrant_success:
            try:
                await db.execute(
                    select(DocumentModel).where(DocumentModel.id == doc_id)
                )
                result = await db.execute(
                    select(DocumentModel).where(DocumentModel.id == doc_id)
                )
                doc = result.scalar_one_or_none()
                if doc:
                    doc.stored_in_qdrant = 1
                    await db.commit()
            except Exception as e:
                print(f"⚠️ Failed to update Qdrant status: {e}")
        
    except Exception as e:
        print(f"⚠️ Qdrant not available, using in-memory store: {e}")
    
    return True


async def search_chunks(
    query: str,
    top_k: int = 8,
    collection: str = "default"
) -> List[Dict[str, Any]]:
    """Search for relevant chunks - tries Qdrant semantic search first, falls back to keyword matching"""
    
    # Try Qdrant semantic search first
    try:
        from workers.rag_worker.embedder import Embedder
        from workers.rag_worker.vector_store import VectorStore
        
        embedder = Embedder()
        vector_store = VectorStore()
        
        # Generate query embedding
        query_embedding = embedder.embed(query)
        
        # Search in Qdrant
        results = vector_store.search(
            query_vector=query_embedding,
            collection=collection,
            top_k=top_k
        )
        
        if results:
            print(f"✅ Qdrant returned {len(results)} results for query: {query[:50]}...")
            return results
            
    except Exception as e:
        print(f"⚠️ Qdrant search failed, falling back to keyword search: {e}")
    
    # Fallback: keyword matching on in-memory store
    results = []
    query_words = set(query.lower().split())
    # Remove common stop words for better matching
    stop_words = {'what', 'do', 'you', 'know', 'about', 'the', 'is', 'a', 'an', 'in', 'on', 'at', 'for', 'to', 'of', 'and', 'or'}
    query_keywords = query_words - stop_words
    
    for doc_id, chunks in CHUNKS_STORE.items():
        doc_info = DOCUMENTS_STORE.get(doc_id, {})
        doc_collection = doc_info.get("collection", "default")
        
        if doc_collection != collection:
            continue
            
        for chunk in chunks:
            chunk_text = chunk.get("text", "")
            chunk_words = set(chunk_text.lower().split())
            
            # Calculate overlap with keywords
            overlap = len(query_keywords & chunk_words) if query_keywords else 0
            
            # Also check for partial word matches (e.g., "me" in "name")
            partial_matches = 0
            for query_word in query_words:
                if any(query_word in chunk_word for chunk_word in chunk_words):
                    partial_matches += 1
            
            # Boost score for smaller documents (likely more focused/personal)
            doc_size_boost = 1.0
            if len(chunks) <= 3:  # Small document
                doc_size_boost = 2.0
            
            # Calculate score
            if overlap > 0 or partial_matches > 0:
                keyword_score = overlap / max(len(query_keywords), 1) if query_keywords else 0
                partial_score = partial_matches / len(query_words)
                score = (keyword_score + partial_score) * doc_size_boost
                
                results.append({
                    "text": chunk_text,
                    "score": score,
                    "doc_id": doc_id,
                    "filename": chunk.get("filename", "unknown"),
                    "chunk_index": chunk.get("chunk_index", 0)
                })
    
    # If no keyword matches but we have documents, return ALL chunks as context
    # (prioritize small documents like "me.pdf" first)
    if not results:
        print(f"⚠️ No keyword matches for query '{query}', returning all documents")
        all_chunks_by_size = []
        
        for doc_id, chunks in CHUNKS_STORE.items():
            doc_info = DOCUMENTS_STORE.get(doc_id, {})
            if doc_info.get("collection", "default") != collection:
                continue
            
            # Add all chunks with priority to smaller documents
            for i, chunk in enumerate(chunks):
                priority = 1.0 / (len(chunks) + 1)  # Smaller docs get higher priority
                all_chunks_by_size.append({
                    "text": chunk.get("text", ""),
                    "score": priority,
                    "doc_id": doc_id,
                    "filename": chunk.get("filename", "unknown"),
                    "chunk_index": chunk.get("chunk_index", i),
                    "doc_size": len(chunks)
                })
        
        # Sort by priority (smaller docs first)
        all_chunks_by_size.sort(key=lambda x: (-x["score"], x["doc_id"]))
        results = all_chunks_by_size[:top_k]
    
    # Sort by score and return top_k
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_k]


# ==================== RAG Context Builder ====================

async def get_rag_context(query: str, collection: str = "default", top_k: int = 8) -> str:
    """
    Get relevant context from documents for a query.
    Used by the chat system to augment prompts.
    """
    results = await search_chunks(query, top_k, collection)
    
    if not results:
        return ""
    
    context_parts = []
    for i, result in enumerate(results, 1):
        context_parts.append(
            f"[Source {i}: {result.get('filename', 'document')}]\n{result['text']}"
        )
    
    return "\n\n---\n\n".join(context_parts)
