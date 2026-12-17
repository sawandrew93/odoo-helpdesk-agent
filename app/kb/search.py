# app/kb/search.py
# Vector search abstraction (Qdrant or pgvector)
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

from app.config import settings
from app.kb.embeddings import embed_text
from app.kb.models import KBEntry, KBMatch

logger = logging.getLogger(__name__)


class VectorBackend(Enum):
    QDRANT = "qdrant"
    PGVECTOR = "pgvector"


@dataclass
class VectorClient:
    backend: VectorBackend
    client: any = None  # QdrantClient or session_maker
    collection_name: str = "kb_entries"


_vector_client: Optional[VectorClient] = None


def get_vector_client() -> VectorClient:
    global _vector_client
    if _vector_client is not None:
        return _vector_client

    backend = VectorBackend(settings.vector_backend)

    if backend == VectorBackend.QDRANT:
        from qdrant_client import QdrantClient
        _vector_client = VectorClient(
            backend=backend,
            client=QdrantClient(
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key,
            ),
            collection_name="kb_entries",
        )
        # Ensure collection exists
        try:
            _vector_client.client.get_collection("kb_entries")
        except Exception:
            _vector_client.client.create_collection(
                collection_name="kb_entries",
                vectors_config={"size": 768, "distance": "Cosine"},  # nomic-embed-text produces 768-dim vectors
            )
            logger.info("Created Qdrant collection: kb_entries")

    elif backend == VectorBackend.PGVECTOR:
        from app.database import session_maker
        _vector_client = VectorClient(
            backend=backend,
            client=session_maker,
        )

    return _vector_client


class VectorSearch(ABC):
    @abstractmethod
    def search(self, query: str, top_k: int, threshold: float) -> List[KBMatch]:
        pass

    @abstractmethod
    def close(self):
        pass


class QdrantSearch(VectorSearch):
    def __init__(self, client: VectorClient):
        self.client = client.client

    def search(self, query: str, top_k: int, threshold: float) -> List[KBMatch]:
        query_vector = embed_text(query)
        results = self.client.search(
            collection_name="kb_entries",
            query_vector=query_vector,
            limit=top_k,
            score_threshold=threshold,
            with_payload=True,
        )
        matches = []
        for hit in results:
            payload = hit.payload
            entry = KBEntry(
                id=payload["id"],
                title=payload["title"],
                problem=payload["problem"],
                solution=payload["solution"],
                category=payload.get("category"),
                tags=payload.get("tags", []),
                assigned_team=payload.get("assigned_team"),
                assigned_user=payload.get("assigned_user"),
                status=payload.get("status", "active"),
                root_cause=payload.get("root_cause"),
                risk_level=payload.get("risk_level"),
                compliance_notes=payload.get("compliance_notes"),
                prerequisites=payload.get("prerequisites"),
                confidence_score=payload.get("confidence_score"),
            )
            matches.append(KBMatch(entry=entry, score=hit.score))
        return matches

    def close(self):
        pass


class PgVectorSearch(VectorSearch):
    def __init__(self, session_maker):
        self.session_maker = session_maker

    def search(self, query: str, top_k: int, threshold: float) -> List[KBMatch]:
        from sqlalchemy import text
        from app.database import KBEntry as DBKBEntry

        query_vector = embed_text(query)
        # Use raw SQL for cosine similarity with pgvector
        # Use CAST function instead of :: cast to avoid parameter binding issues
        sql = text("""
            SELECT id, title, problem, solution, category, tags, assigned_team, assigned_user, status,
                   root_cause, risk_level, compliance_notes, prerequisites, confidence_score,
                   1 - (embedding <=> CAST(:query_vector AS vector)) AS similarity
            FROM kb_entries
            WHERE status = 'active' AND embedding IS NOT NULL
            ORDER BY embedding <=> CAST(:query_vector AS vector)
            LIMIT :top_k
        """)
        with self.session_maker() as session:
            result = session.execute(sql, {"query_vector": query_vector, "top_k": top_k})
            matches = []
            for row in result:
                if row.similarity < threshold:
                    continue
                entry = KBEntry(
                    id=row.id,
                    title=row.title,
                    problem=row.problem,
                    solution=row.solution,
                    category=row.category,
                    tags=row.tags or [],
                    assigned_team=row.assigned_team,
                    assigned_user=row.assigned_user,
                    status=row.status,
                    root_cause=row.root_cause,
                    risk_level=row.risk_level,
                    compliance_notes=row.compliance_notes,
                    prerequisites=row.prerequisites,
                    confidence_score=row.confidence_score,
                )
                matches.append(KBMatch(entry=entry, score=row.similarity))
            return matches

    def close(self):
        pass


def get_searcher() -> VectorSearch:
    client = get_vector_client()
    if client.backend == VectorBackend.QDRANT:
        return QdrantSearch(client)
    elif client.backend == VectorBackend.PGVECTOR:
        return PgVectorSearch(client.client)
    raise ValueError(f"Unknown backend: {client.backend}")


def search_kb(query: str, top_k: int = None, threshold: float = None) -> List[KBMatch]:
    """High-level search function."""
    top_k = top_k or settings.top_k_matches
    threshold = threshold or settings.similarity_threshold
    searcher = get_searcher()
    try:
        return searcher.search(query, top_k, threshold)
    finally:
        searcher.close()