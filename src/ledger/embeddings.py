from __future__ import annotations

import chromadb
from chromadb.config import Settings as ChromaSettings
from sentence_transformers import SentenceTransformer

from config import settings


class TermEmbeddingStore:
    """Thin wrapper around ChromaDB for term similarity lookups.

    One collection named 'terms' stores embeddings keyed by term_id.
    The embedding model runs locally — no API calls.
    """

    _model: SentenceTransformer | None = None

    def __init__(self, chroma_path: str = settings.chroma_path):
        self._client = chromadb.PersistentClient(
            path=chroma_path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._collection = self._client.get_or_create_collection(
            name="terms",
            metadata={"hnsw:space": "cosine"},
        )

    def _get_model(self) -> SentenceTransformer:
        if self._model is None:
            TermEmbeddingStore._model = SentenceTransformer(settings.embedding_model)
        return self._model

    def _embed(self, text: str) -> list[float]:
        model = self._get_model()
        return model.encode(text, normalize_embeddings=True).tolist()

    def add_term_embedding(self, term_id: str, term_name: str, definition: str) -> None:
        """Embed and store a term. The query text is name + definition so
        that similarity search catches both synonym names and paraphrased
        definitions."""
        text = f"{term_name}: {definition}"
        embedding = self._embed(text)
        self._collection.upsert(
            ids=[term_id],
            embeddings=[embedding],
            metadatas=[{"term_name": term_name, "definition": definition}],
        )

    def find_similar_terms(
        self,
        query: str,
        threshold: float = settings.term_dedup_similarity_threshold,
        top_k: int = 5,
    ) -> list[dict]:
        """Return terms whose cosine similarity to the query exceeds threshold.

        ChromaDB returns distances in [0, 2] for cosine space (distance = 1 - similarity).
        We convert: similarity = 1 - distance.
        """
        if self._collection.count() == 0:
            return []

        embedding = self._embed(query)
        results = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(top_k, self._collection.count()),
            include=["metadatas", "distances"],
        )

        matches = []
        for meta, distance in zip(results["metadatas"][0], results["distances"][0]):
            similarity = 1.0 - distance
            if similarity >= threshold:
                matches.append({
                    "term_name": meta["term_name"],
                    "definition": meta["definition"],
                    "similarity": round(similarity, 4),
                })
        return matches


# Module-level singleton — created lazily on first use
_store: TermEmbeddingStore | None = None


def get_store() -> TermEmbeddingStore:
    global _store
    if _store is None:
        _store = TermEmbeddingStore()
    return _store
