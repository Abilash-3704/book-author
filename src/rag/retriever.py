"""
Three-tier retrieval for fact-checking.

Tier 1 — Local ChromaDB corpus
    A separate "corpus" collection of indexed textbook / paper chunks.
    If the collection is empty (Phase 3: not yet populated), skip to Tier 2.
    Threshold: similarity > 0.85 → stop here.

Tier 2 — Wikipedia
    Public MediaWiki API, no key required.
    Always attempted if Tier 1 misses.

Tier 3 — Not found
    No content could be retrieved. The claim will be auto-flagged.

Returns a dict the fact_checker node passes to the LLM for judgement:
    {
        "content": str,    # raw text to verify against (empty on Tier 3)
        "url":     str,    # citation URL (empty on Tier 3)
        "source":  str,    # "local_corpus" | "wikipedia" | "none"
        "tier":    int,    # 1 | 2 | 3
    }
"""
import threading

import chromadb
from chromadb.config import Settings as ChromaSettings
from sentence_transformers import SentenceTransformer

from config import settings
from src.rag.sources.wikipedia import search_wikipedia

# ---------------------------------------------------------------------------
# Thread-safe lazy singletons
# ---------------------------------------------------------------------------
# Both the ChromaDB collection and the SentenceTransformer model are expensive
# to initialise (disk I/O + 80 MB model load). We initialise each at most once
# using double-checked locking so parallel chapter threads don't race.

_corpus_client: chromadb.ClientAPI | None = None
_corpus_collection = None
_corpus_lock = threading.Lock()

_embedder: SentenceTransformer | None = None
_embedder_lock = threading.Lock()


def _get_corpus_collection():
    global _corpus_client, _corpus_collection
    if _corpus_collection is not None:
        return _corpus_collection
    with _corpus_lock:
        if _corpus_collection is None:
            _corpus_client = chromadb.PersistentClient(
                path=settings.chroma_path,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            _corpus_collection = _corpus_client.get_or_create_collection(
                name="corpus",
                metadata={"hnsw:space": "cosine"},
            )
    return _corpus_collection


def _get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is not None:
        return _embedder
    with _embedder_lock:
        if _embedder is None:
            _embedder = SentenceTransformer(settings.embedding_model)
    return _embedder


def retrieve_for_claim(claim: str, search_query: str | None = None) -> dict:
    """Retrieve reference content for a claim.

    search_query — a focused 2-4 word Wikipedia article title to search with.
    Falls back to the full claim text if not provided.
    """
    wiki_query = search_query or claim
    # ------------------------------------------------------------------
    # Tier 1: local corpus
    # ------------------------------------------------------------------
    collection = _get_corpus_collection()
    if collection.count() > 0:
        embedding = _get_embedder().encode(claim, normalize_embeddings=True).tolist()

        result = collection.query(
            query_embeddings=[embedding],
            n_results=1,
            include=["documents", "metadatas", "distances"],
        )
        distance = result["distances"][0][0]
        similarity = 1.0 - distance
        if similarity > settings.local_corpus_similarity_threshold:
            doc = result["documents"][0][0]
            meta = result["metadatas"][0][0]
            return {
                "content": doc,
                "url": meta.get("url", ""),
                "source": "local_corpus",
                "tier": 1,
            }

    # ------------------------------------------------------------------
    # Tier 2: Wikipedia
    # ------------------------------------------------------------------
    wiki = search_wikipedia(wiki_query)
    if wiki["found"] and wiki["content"]:
        return {
            "content": wiki["content"],
            "url": wiki["url"],
            "source": "wikipedia",
            "tier": 2,
        }

    # ------------------------------------------------------------------
    # Tier 3: nothing found
    # ------------------------------------------------------------------
    return {"content": "", "url": "", "source": "none", "tier": 3}
