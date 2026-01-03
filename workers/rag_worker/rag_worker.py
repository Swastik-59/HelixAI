"""
RAG Worker - Retrieval Augmented Generation
Handles document ingestion, embedding, storage, and retrieval
"""
import asyncio
import hashlib
import uuid
from typing import Dict, Any, List, Optional
from datetime import datetime
from workers.base.worker import BaseWorker


class RAGWorker(BaseWorker):
    def __init__(self):
        super().__init__(worker_type="rag", capabilities=["rag"], health_port=8083)
        self.vector_store = None
        self.embedder = None
        self._qdrant_available = False
        self._init_error = None
        self._initialize()
    
    def _initialize(self):
        """Initialize vector store and embedder - fails gracefully if dependencies unavailable"""
        try:
            from workers.rag_worker.vector_store import VectorStore
            from workers.rag_worker.embedder import Embedder
            
            self.vector_store = VectorStore()
            self.embedder = Embedder()
            self._qdrant_available = True
            print(f"🧠 RAG Worker initialized with {self.embedder.model_name}")
        except ImportError as e:
            self._init_error = f"RAG dependencies not installed: {e}"
            print(f"⚠️  {self._init_error}")
            print("   Install with: pip install qdrant-client sentence-transformers")
        except Exception as e:
            self._init_error = f"Qdrant connection failed: {e}"
            print(f"⚠️  {self._init_error}")
            print("   Make sure Qdrant is running: docker run -p 6333:6333 qdrant/qdrant")
            print("   RAG Worker will still register but RAG operations will fail until Qdrant is available")
    
    async def check_health(self) -> Dict[str, Any]:
        """Override health check to include Qdrant status"""
        base_health = await super().check_health()
        base_health["qdrant_available"] = self._qdrant_available
        if self._init_error:
            base_health["init_error"] = self._init_error
        return base_health
    
    async def is_ready(self) -> bool:
        """Worker is ready even if Qdrant is not available (will fail gracefully on execute)"""
        return True
    
    async def execute(self, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute RAG operation"""
        print("🔍 Executing RAG task...")
        
        # Check if Qdrant is available
        if not self._qdrant_available:
            # Try to reconnect
            self._initialize()
            if not self._qdrant_available:
                return {
                    "status": "error",
                    "error": self._init_error or "Qdrant is not available",
                    "worker_id": self.worker_id,
                    "worker_type": self.worker_type,
                    "output_data": {},
                    "hint": "Make sure Qdrant is running: docker run -p 6333:6333 qdrant/qdrant",
                    "processed_at": datetime.utcnow().isoformat(),
                }
        
        input_data = task_data.get("input_data", {})
        operation = input_data.get("operation", "search")
        
        try:
            if operation == "ingest":
                result = await self._ingest(input_data)
            elif operation == "search":
                result = await self._search(input_data)
            elif operation == "delete":
                result = await self._delete(input_data)
            elif operation == "list":
                result = await self._list(input_data)
            else:
                return {
                    "status": "error",
                    "error": f"Unknown operation: {operation}",
                    "available_operations": ["ingest", "search", "delete", "list"],
                    "output_data": {}
                }
            
            print(f"✅ RAG operation '{operation}' completed")
            return {
                "status": "success",
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": result,
                "operation": operation,
                "processed_at": datetime.utcnow().isoformat(),
            }
            
        except Exception as e:
            print(f"❌ RAG operation failed: {e}")
            return {
                "status": "error",
                "error": str(e),
                "worker_id": self.worker_id,
                "worker_type": self.worker_type,
                "output_data": {},
                "processed_at": datetime.utcnow().isoformat(),
            }
    
    async def _ingest(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Ingest documents into vector store"""
        documents = input_data.get("documents", [])
        collection = input_data.get("collection", "default")
        chunk_size = input_data.get("chunk_size", 512)
        chunk_overlap = input_data.get("chunk_overlap", 50)
        
        if not documents:
            return {"error": "No documents provided"}
        
        # Process documents
        chunks = []
        for doc in documents:
            doc_chunks = self._chunk_text(
                text=doc.get("content", ""),
                doc_id=doc.get("id", str(uuid.uuid4())),
                metadata=doc.get("metadata", {}),
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap
            )
            chunks.extend(doc_chunks)
        
        # Generate embeddings
        texts = [c["text"] for c in chunks]
        embeddings = await asyncio.to_thread(self.embedder.embed_batch, texts)
        
        # Store in vector database
        stored_ids = await asyncio.to_thread(
            self.vector_store.add_vectors,
            vectors=embeddings,
            payloads=chunks,
            collection=collection
        )
        
        return {
            "documents_ingested": len(documents),
            "chunks_created": len(chunks),
            "collection": collection,
            "stored_ids": stored_ids[:10]  # Return first 10 IDs
        }
    
    async def _search(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Search for relevant documents with source citations"""
        query = input_data.get("query")
        collection = input_data.get("collection", "default")
        top_k = input_data.get("top_k", 5)
        score_threshold = input_data.get("score_threshold", 0.0)
        include_citations = input_data.get("include_citations", True)
        
        if not query:
            return {"error": "No query provided"}
        
        # Generate query embedding
        query_embedding = await asyncio.to_thread(self.embedder.embed, query)
        
        # Search vector store
        results = await asyncio.to_thread(
            self.vector_store.search,
            query_vector=query_embedding,
            collection=collection,
            top_k=top_k,
            score_threshold=score_threshold
        )
        
        # Build context with source citations
        if include_citations and results:
            context_parts = []
            citations = []
            
            for idx, result in enumerate(results):
                source_num = idx + 1
                text = result.get("text", "")
                metadata = result.get("metadata", {})
                filename = metadata.get("filename", "Unknown source")
                chunk_idx = result.get("chunk_index", 0)
                score = result.get("score", 0)
                
                # Format context with citation marker
                context_parts.append(f"[{source_num}] {text}")
                
                # Build citation entry
                citations.append({
                    "number": source_num,
                    "filename": filename,
                    "chunk_index": chunk_idx,
                    "relevance_score": round(score, 3),
                    "preview": text[:100] + "..." if len(text) > 100 else text,
                })
            
            combined_context = "\n\n".join(context_parts)
            
            return {
                "query": query,
                "results": results,
                "context": combined_context,
                "citations": citations,
                "collection": collection,
                "num_results": len(results),
                "citation_format": "Use [1], [2], etc. to reference sources"
            }
        
        return {
            "query": query,
            "results": results,
            "collection": collection,
            "num_results": len(results)
        }
    
    async def _delete(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Delete documents from vector store"""
        doc_ids = input_data.get("doc_ids", [])
        collection = input_data.get("collection", "default")
        
        if not doc_ids:
            return {"error": "No document IDs provided"}
        
        deleted = await asyncio.to_thread(
            self.vector_store.delete_vectors,
            ids=doc_ids,
            collection=collection
        )
        
        return {
            "deleted_count": deleted,
            "collection": collection
        }
    
    async def _list(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """List collections and their stats"""
        collections = await asyncio.to_thread(self.vector_store.list_collections)
        return {"collections": collections}
    
    def _chunk_text(
        self,
        text: str,
        doc_id: str,
        metadata: Dict[str, Any],
        chunk_size: int = 512,
        chunk_overlap: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Split text into overlapping chunks with semantic boundary awareness.
        
        Improvements:
        - Respects paragraph boundaries when possible
        - Respects sentence boundaries within chunks
        - Maintains context with overlapping windows
        - Stores position metadata for citations
        """
        import re
        
        chunks = []
        
        # First, split by paragraphs (double newlines)
        paragraphs = re.split(r'\n\s*\n', text)
        paragraphs = [p.strip() for p in paragraphs if p.strip()]
        
        current_chunk = []
        current_length = 0
        chunk_start_pos = 0
        text_pos = 0
        
        for para_idx, paragraph in enumerate(paragraphs):
            para_words = paragraph.split()
            para_length = len(para_words)
            
            # If single paragraph exceeds chunk size, split by sentences
            if para_length > chunk_size:
                # Split paragraph into sentences
                sentences = re.split(r'(?<=[.!?])\s+', paragraph)
                
                for sent_idx, sentence in enumerate(sentences):
                    sent_words = sentence.split()
                    sent_length = len(sent_words)
                    
                    if current_length + sent_length > chunk_size and current_chunk:
                        # Save current chunk
                        chunk_text = " ".join(current_chunk)
                        chunk_id = hashlib.md5(f"{doc_id}_{len(chunks)}".encode()).hexdigest()
                        
                        chunks.append({
                            "id": chunk_id,
                            "text": chunk_text,
                            "doc_id": doc_id,
                            "chunk_index": len(chunks),
                            "start_position": chunk_start_pos,
                            "paragraph_index": para_idx,
                            "metadata": {
                                **metadata,
                                "chunk_type": "sentence_split",
                            }
                        })
                        
                        # Keep overlap
                        overlap_words = current_chunk[-chunk_overlap:] if len(current_chunk) > chunk_overlap else current_chunk
                        current_chunk = overlap_words + sent_words
                        current_length = len(current_chunk)
                        chunk_start_pos = text_pos
                    else:
                        current_chunk.extend(sent_words)
                        current_length += sent_length
                    
                    text_pos += sent_length
            else:
                # Check if adding this paragraph exceeds limit
                if current_length + para_length > chunk_size and current_chunk:
                    # Save current chunk
                    chunk_text = " ".join(current_chunk)
                    chunk_id = hashlib.md5(f"{doc_id}_{len(chunks)}".encode()).hexdigest()
                    
                    chunks.append({
                        "id": chunk_id,
                        "text": chunk_text,
                        "doc_id": doc_id,
                        "chunk_index": len(chunks),
                        "start_position": chunk_start_pos,
                        "paragraph_index": para_idx,
                        "metadata": {
                            **metadata,
                            "chunk_type": "paragraph_split",
                        }
                    })
                    
                    # Keep overlap
                    overlap_words = current_chunk[-chunk_overlap:] if len(current_chunk) > chunk_overlap else current_chunk
                    current_chunk = overlap_words + para_words
                    current_length = len(current_chunk)
                    chunk_start_pos = text_pos
                else:
                    current_chunk.extend(para_words)
                    current_length += para_length
                
                text_pos += para_length
        
        # Don't forget the last chunk
        if current_chunk:
            chunk_text = " ".join(current_chunk)
            chunk_id = hashlib.md5(f"{doc_id}_{len(chunks)}".encode()).hexdigest()
            
            chunks.append({
                "id": chunk_id,
                "text": chunk_text,
                "doc_id": doc_id,
                "chunk_index": len(chunks),
                "start_position": chunk_start_pos,
                "paragraph_index": len(paragraphs) - 1,
                "metadata": {
                    **metadata,
                    "chunk_type": "final",
                }
            })
        
        return chunks


if __name__ == "__main__":
    asyncio.run(RAGWorker().start())
