"""Local embedding and vector store (swappable behind Protocols)."""
from backend.vector.base import Embedder, VectorHit, VectorStore
from backend.vector.hash_embedder import HashEmbedder
from backend.vector.memory_store import MemoryVectorStore

__all__ = ["Embedder", "VectorHit", "VectorStore", "HashEmbedder", "MemoryVectorStore"]
