"""
Vector Store - Qdrant client for storing and searching embeddings
"""
from typing import List, Dict, Any, Optional
import uuid
import os


class VectorStore:
    """Qdrant vector database client"""
    
    def __init__(self, host: str = None, port: int = None):
        """
        Initialize Qdrant client
        
        Args:
            host: Qdrant server host (default from QDRANT_HOST env or localhost)
            port: Qdrant server port (default from QDRANT_PORT env or 6333)
        """
        self.host = host or os.getenv("QDRANT_HOST", "localhost")
        self.port = port or int(os.getenv("QDRANT_PORT", "6333"))
        self.client = None
        self._connect()
    
    def _connect(self):
        """Connect to Qdrant - raises exception if connection fails"""
        try:
            from qdrant_client import QdrantClient
            from qdrant_client.models import Distance, VectorParams
            
            self.client = QdrantClient(host=self.host, port=self.port, timeout=5)
            self.Distance = Distance
            self.VectorParams = VectorParams
            
            # Test connection with a simple operation
            self.client.get_collections()
            
            print(f"✅ Connected to Qdrant at {self.host}:{self.port}")
            
        except ImportError:
            raise ImportError(
                "qdrant-client not installed. "
                "Install with: pip install qdrant-client"
            )
        except Exception as e:
            raise ConnectionError(
                f"Could not connect to Qdrant at {self.host}:{self.port}: {e}. "
                f"Make sure Qdrant is running: docker run -p 6333:6333 qdrant/qdrant"
            )
    
    def create_collection(
        self,
        collection: str,
        dimension: int = 384,
        distance: str = "Cosine"
    ):
        """
        Create a new collection
        
        Args:
            collection: Collection name
            dimension: Vector dimension
            distance: Distance metric (Cosine, Euclid, Dot)
        """
        from qdrant_client.models import Distance, VectorParams
        
        distance_map = {
            "Cosine": Distance.COSINE,
            "Euclid": Distance.EUCLID,
            "Dot": Distance.DOT
        }
        
        try:
            self.client.create_collection(
                collection_name=collection,
                vectors_config=VectorParams(
                    size=dimension,
                    distance=distance_map.get(distance, Distance.COSINE)
                )
            )
            print(f"✅ Created collection: {collection}")
        except Exception as e:
            if "already exists" in str(e).lower():
                print(f"✅ Collection '{collection}' already exists")
            else:
                raise
    
    def add_vectors(
        self,
        vectors: List[List[float]],
        payloads: List[Dict[str, Any]],
        collection: str = "default"
    ) -> List[str]:
        """
        Add vectors to collection
        
        Args:
            vectors: List of embedding vectors
            payloads: List of metadata dicts
            collection: Collection name
        
        Returns:
            List of stored vector IDs
        """
        from qdrant_client.models import PointStruct
        
        # Ensure collection exists
        if not self._collection_exists(collection):
            self.create_collection(collection, dimension=len(vectors[0]))
        
        # Create points
        points = []
        ids = []
        for i, (vector, payload) in enumerate(zip(vectors, payloads)):
            point_id = payload.get("id", str(uuid.uuid4()))
            ids.append(point_id)
            points.append(
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=payload
                )
            )
        
        # Upload to Qdrant
        self.client.upsert(
            collection_name=collection,
            points=points
        )
        
        print(f"✅ Stored {len(points)} vectors in '{collection}'")
        return ids
    
    def search(
        self,
        query_vector: List[float],
        collection: str = "default",
        top_k: int = 5,
        score_threshold: float = 0.0,
        filter_conditions: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Search for similar vectors
        
        Args:
            query_vector: Query embedding
            collection: Collection name
            top_k: Number of results
            score_threshold: Minimum similarity score
            filter_conditions: Optional Qdrant filter conditions
        
        Returns:
            List of results with scores and payloads
        """
        if not self._collection_exists(collection):
            return []
        
        # Build Qdrant filter from conditions
        qdrant_filter = None
        if filter_conditions:
            from qdrant_client.models import Filter, FieldCondition, MatchValue, Range
            must_conditions = []
            for key, value in filter_conditions.items():
                if isinstance(value, dict):
                    if "$in" in value:
                        # Match any of the values
                        for v in value["$in"]:
                            must_conditions.append(
                                FieldCondition(key=key, match=MatchValue(value=v))
                            )
                    elif "$gte" in value:
                        must_conditions.append(
                            FieldCondition(key=key, range=Range(gte=value["$gte"]))
                        )
                else:
                    must_conditions.append(
                        FieldCondition(key=key, match=MatchValue(value=value))
                    )
            if must_conditions:
                qdrant_filter = Filter(must=must_conditions)
        
        results = self.client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=top_k,
            score_threshold=score_threshold,
            query_filter=qdrant_filter,
            with_payload=True
        )
        
        # Format results - include full payload for memory support
        formatted = []
        for result in results.points:
            formatted.append({
                "id": result.id,
                "score": result.score,
                "text": result.payload.get("text", "") or result.payload.get("content", "") if result.payload else "",
                "doc_id": result.payload.get("doc_id") if result.payload else None,
                "metadata": result.payload.get("metadata", {}) if result.payload else {},
                "payload": result.payload  # Full payload for memory service
            })
        
        return formatted
    
    def delete_vectors(
        self,
        ids: List[str],
        collection: str = "default"
    ) -> int:
        """
        Delete vectors by IDs
        
        Args:
            ids: List of vector IDs
            collection: Collection name
        
        Returns:
            Number of deleted vectors
        """
        from qdrant_client.models import PointIdsList
        
        if not self._collection_exists(collection):
            return 0
        
        self.client.delete(
            collection_name=collection,
            points_selector=PointIdsList(points=ids)
        )
        
        return len(ids)
    
    def list_collections(self) -> List[Dict[str, Any]]:
        """List all collections with stats"""
        collections = self.client.get_collections().collections
        
        result = []
        for col in collections:
            info = self.client.get_collection(col.name)
            result.append({
                "name": col.name,
                "vectors_count": info.vectors_count,
                "points_count": info.points_count
            })
        
        return result
    
    def _collection_exists(self, collection: str) -> bool:
        """Check if collection exists"""
        try:
            self.client.get_collection(collection)
            return True
        except Exception:
            return False

    def upsert_vectors(
        self,
        collection: str,
        ids: List[str],
        vectors: List[List[float]],
        payloads: List[Dict[str, Any]]
    ) -> List[str]:
        """
        Upsert vectors (insert or update)
        
        Args:
            collection: Collection name
            ids: List of vector IDs
            vectors: List of embedding vectors
            payloads: List of metadata dicts
        
        Returns:
            List of upserted vector IDs
        """
        from qdrant_client.models import PointStruct
        
        # Ensure collection exists
        if not self._collection_exists(collection):
            self.create_collection(collection, dimension=len(vectors[0]))
        
        points = [
            PointStruct(id=id, vector=vector, payload=payload)
            for id, vector, payload in zip(ids, vectors, payloads)
        ]
        
        self.client.upsert(
            collection_name=collection,
            points=points
        )
        
        return ids

    def get_by_id(
        self,
        collection: str,
        id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Get a single vector by ID
        
        Args:
            collection: Collection name
            id: Vector ID
        
        Returns:
            Dict with id, vector, and payload, or None
        """
        if not self._collection_exists(collection):
            return None
        
        try:
            results = self.client.retrieve(
                collection_name=collection,
                ids=[id],
                with_payload=True,
                with_vectors=True
            )
            if results:
                point = results[0]
                return {
                    "id": point.id,
                    "vector": point.vector,
                    "payload": point.payload
                }
        except Exception as e:
            print(f"⚠️  Failed to get vector by ID: {e}")
        
        return None

    def delete_by_ids(
        self,
        collection: str,
        ids: List[str]
    ) -> int:
        """
        Delete vectors by IDs
        
        Args:
            collection: Collection name
            ids: List of vector IDs to delete
        
        Returns:
            Number of deleted vectors
        """
        from qdrant_client.models import PointIdsList
        
        if not self._collection_exists(collection):
            return 0
        
        self.client.delete(
            collection_name=collection,
            points_selector=PointIdsList(points=ids)
        )
        
        return len(ids)

    def scroll(
        self,
        collection: str,
        limit: int = 100,
        filter_conditions: Optional[Dict[str, Any]] = None,
        offset: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Scroll through all vectors in collection
        
        Args:
            collection: Collection name
            limit: Max results per batch
            filter_conditions: Optional filter
            offset: Pagination offset
        
        Returns:
            List of results with payloads
        """
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        
        if not self._collection_exists(collection):
            return []
        
        # Build filter if provided
        qdrant_filter = None
        if filter_conditions:
            conditions = []
            for key, value in filter_conditions.items():
                if isinstance(value, dict) and "$in" in value:
                    # Handle $in operator
                    for v in value["$in"]:
                        conditions.append(
                            FieldCondition(key=key, match=MatchValue(value=v))
                        )
                else:
                    conditions.append(
                        FieldCondition(key=key, match=MatchValue(value=value))
                    )
            if conditions:
                qdrant_filter = Filter(should=conditions) if len(conditions) > 1 else Filter(must=conditions)
        
        try:
            results, next_offset = self.client.scroll(
                collection_name=collection,
                limit=limit,
                with_payload=True,
                with_vectors=False,
                scroll_filter=qdrant_filter,
                offset=offset
            )
            
            return [{"id": r.id, "payload": r.payload} for r in results]
        except Exception as e:
            print(f"⚠️  Scroll failed: {e}")
            return []
