# app/kb/embeddings.py
# Embeddings via Ollama (no local ML dependencies)
import logging
from functools import lru_cache
from typing import List

import numpy as np
import ollama

from app.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_ollama_client() -> ollama.Client:
    """Get cached Ollama client."""
    logger.info(f"Connecting to Ollama at {settings.ollama_host}")
    headers = {}
    if settings.ollama_api_key:
        headers["Authorization"] = f"Bearer {settings.ollama_api_key}"
    client = ollama.Client(host=settings.ollama_host, headers=headers or None)
    # Verify connection
    client.list()
    return client


def embed_text(text: str) -> List[float]:
    """Generate embedding for a single text using Ollama."""
    client = get_ollama_client()
    response = client.embeddings(model=settings.embedding_model, prompt=text)
    embedding = response["embedding"]
    # Normalize
    arr = np.array(embedding, dtype=np.float32)
    norm = np.linalg.norm(arr)
    if norm > 0:
        arr = arr / norm
    return arr.tolist()


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Generate embeddings for multiple texts (batch)."""
    client = get_ollama_client()
    embeddings = []
    for text in texts:
        response = client.embeddings(model=settings.embedding_model, prompt=text)
        embedding = response["embedding"]
        arr = np.array(embedding, dtype=np.float32)
        norm = np.linalg.norm(arr)
        if norm > 0:
            arr = arr / norm
        embeddings.append(arr.tolist())
    return embeddings


def cosine_similarity(a: List[float], b: List[float]) -> float:
    """Compute cosine similarity between two normalized vectors."""
    return float(np.dot(a, b))