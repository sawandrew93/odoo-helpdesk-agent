# app/kb/hybrid_search.py
# Hybrid search combining vector (semantic) + BM25 (keyword) with optional re-ranking
import logging
import re
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from collections import Counter
import math

from app.config import settings
from app.database import KBEntry as DBKBEntry, get_sync_session
from app.kb.models import KBEntry, KBMatch
from app.kb.search import search_kb, get_vector_client, VectorBackend
from app.kb.embeddings import embed_text

logger = logging.getLogger(__name__)


@dataclass
class SearchConfig:
    """Configuration for hybrid search."""
    vector_weight: float = 0.7
    bm25_weight: float = 0.3
    use_reranker: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    top_k: int = 10  # Initial retrieval count before re-ranking


# BM25 Implementation
class BM25Index:
    """Simple BM25 index for keyword search."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.documents: List[Dict[str, Any]] = []
        self.doc_freqs: Dict[str, int] = {}
        self.doc_lens: List[int] = []
        self.avgdl: float = 0
        self.N: int = 0

    def _tokenize(self, text: str) -> List[str]:
        """Simple tokenization."""
        # Lowercase and split on non-alphanumeric
        tokens = re.findall(r'\b\w+\b', text.lower())
        # Filter stop words
        stop_words = {
            'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
            'of', 'with', 'by', 'from', 'as', 'is', 'was', 'are', 'were', 'be',
            'been', 'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will',
            'would', 'could', 'should', 'may', 'might', 'must', 'can', 'this',
            'that', 'these', 'those', 'i', 'you', 'he', 'she', 'it', 'we', 'they',
            'my', 'your', 'his', 'her', 'its', 'our', 'their'
        }
        return [t for t in tokens if t not in stop_words and len(t) > 2]

    def build(self, documents: List[Dict[str, Any]]):
        """Build BM25 index from documents."""
        self.documents = documents
        self.N = len(documents)
        self.doc_lens = []
        self.doc_freqs = {}

        # First pass: compute document frequencies and lengths
        for doc in documents:
            tokens = self._tokenize(doc.get('search_text', ''))
            self.doc_lens.append(len(tokens))
            unique_tokens = set(tokens)
            for token in unique_tokens:
                self.doc_freqs[token] = self.doc_freqs.get(token, 0) + 1

        self.avgdl = sum(self.doc_lens) / self.N if self.N > 0 else 0

    def search(self, query: str, top_k: int = 10) -> List[tuple[int, float]]:
        """Search and return (doc_index, score) tuples."""
        if self.N == 0:
            return []

        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        scores = []
        for i, doc in enumerate(self.documents):
            doc_tokens = self._tokenize(doc.get('search_text', ''))
            doc_len = self.doc_lens[i]
            score = 0.0

            for token in query_tokens:
                if token not in self.doc_freqs:
                    continue

                # TF
                tf = doc_tokens.count(token)
                if tf == 0:
                    continue

                # IDF
                idf = math.log((self.N - self.doc_freqs[token] + 0.5) /
                               (self.doc_freqs[token] + 0.5) + 1)

                # BM25 formula
                score += idf * (tf * (self.k1 + 1)) / (
                    tf + self.k1 * (1 - self.b + self.b * doc_len / self.avgdl)
                )

            if score > 0:
                scores.append((i, score))

        # Sort by score descending
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


# Global BM25 index
_bm25_index: Optional[BM25Index] = None


def _get_bm25_index() -> BM25Index:
    """Get or build BM25 index."""
    global _bm25_index
    if _bm25_index is not None:
        return _bm25_index

    _bm25_index = BM25Index()

    # Load all active KB entries
    with get_sync_session() as session:
        from sqlalchemy import select
        stmt = select(DBKBEntry).where(DBKBEntry.status == 'active')
        result = session.execute(stmt)
        entries = result.scalars().all()

    # Convert to documents for BM25
    documents = []
    for entry in entries:
        # Combine fields for search
        search_parts = [entry.title, entry.problem, entry.solution]
        if entry.tags:
            search_parts.append(' '.join(entry.tags))
        if entry.category:
            search_parts.append(entry.category)

        documents.append({
            'id': entry.id,
            'search_text': ' '.join(search_parts),
            'entry': entry
        })

    _bm25_index.build(documents)
    logger.info(f"Built BM25 index with {len(documents)} documents")
    return _bm25_index


def hybrid_search(
    query: str,
    top_k: int = None,
    threshold: float = None,
    config: SearchConfig = None
) -> List[KBMatch]:
    """
    Perform hybrid search: vector + BM25 with score fusion.

    Args:
        query: Search query
        top_k: Number of final results
        threshold: Minimum combined score
        config: Search configuration

    Returns:
        List of KBMatch sorted by combined score
    """
    config = config or SearchConfig()
    top_k = top_k or settings.top_k_matches
    threshold = threshold or settings.similarity_threshold

    # 1. Vector search (get more for re-ranking)
    initial_k = max(top_k * 3, config.top_k)
    vector_matches = search_kb(query, top_k=initial_k, threshold=0.0)

    # 2. BM25 search
    bm25_index = _get_bm25_index()
    bm25_results = bm25_index.search(query, top_k=initial_k)

    # 3. Normalize scores to 0-1 range
    vector_scores = {m.entry.id: m.score for m in vector_matches}
    max_vector = max(vector_scores.values()) if vector_scores else 1.0
    normalized_vector = {k: v / max_vector for k, v in vector_scores.items()}

    bm25_scores = {idx: score for idx, score in bm25_results}
    max_bm25 = max(bm25_scores.values()) if bm25_scores else 1.0
    normalized_bm25 = {k: v / max_bm25 for k, v in bm25_scores.items()}

    # 4. Fuse scores
    all_ids = set(normalized_vector.keys()) | set(
        bm25_index.documents[idx]['entry'].id for idx in normalized_bm25.keys()
    )

    fused_scores = []
    for doc_id in all_ids:
        v_score = normalized_vector.get(doc_id, 0.0)
        # Find BM25 index for this doc_id
        b_score = 0.0
        for idx, score in normalized_bm25.items():
            if bm25_index.documents[idx]['entry'].id == doc_id:
                b_score = score
                break

        combined = config.vector_weight * v_score + config.bm25_weight * b_score
        if combined >= threshold:
            fused_scores.append((doc_id, combined, v_score, b_score))

    # 5. Sort and take top_k
    fused_scores.sort(key=lambda x: x[1], reverse=True)
    fused_scores = fused_scores[:top_k]

    # 6. Convert to KBMatch objects
    matches = []
    for doc_id, combined, v_score, b_score in fused_scores:
        # Find the entry
        entry = None
        for m in vector_matches:
            if m.entry.id == doc_id:
                entry = m.entry
                break
        if not entry:
            # Look up from BM25 index
            for idx in bm25_scores:
                if bm25_index.documents[idx]['entry'].id == doc_id:
                    entry = bm25_index.documents[idx]['entry']
                    break

        if entry:
            kb_entry = KBEntry(
                id=entry.id,
                title=entry.title,
                problem=entry.problem,
                solution=entry.solution,
                category=entry.category,
                tags=entry.tags or [],
                assigned_team=entry.assigned_team,
                assigned_user=entry.assigned_user,
                status=entry.status,
                source_url=entry.source_url,
                source_row_id=entry.source_row_id,
            )
            matches.append(KBMatch(entry=kb_entry, score=combined))

    return matches


def rebuild_bm25_index():
    """Force rebuild of BM25 index (call after KB updates)."""
    global _bm25_index
    _bm25_index = None
    return _get_bm25_index()