import uuid
import logging
from pathlib import Path
from collections import Counter

from chromadb.errors import NotFoundError as ChromaNotFoundError
from langchain_chroma import Chroma
from langchain_core.documents import Document

from app.core.config import Settings
from app.rag.embeddings import build_embeddings

logger = logging.getLogger(__name__)


class ChromaVectorStore:
    """Wrapper around a single ChromaDB collection.

    Each department gets its own collection (e.g. 'hr_docs', 'finance_docs').
    This class handles connecting to either a remote ChromaDB server or a
    local persistent directory, indexing documents, and running similarity
    searches with optional access-control metadata filters.

    The store auto-recovers from external collection deletion by rebuilding
    itself on the next operation (get_or_create semantics).
    """

    def __init__(self, settings: Settings, collection_name: str | None = None) -> None:
        """Connect to (or create) the ChromaDB collection.

        Args:
            settings: App-wide config; contains chroma_host, chroma_port, etc.
            collection_name: Which collection to use. Defaults to the value in
                settings.chroma_collection_name ('enterprise_rag_docs').
        """
        self._settings = settings
        self._collection_name = collection_name or settings.chroma_collection_name
        self._store = self._build_store()

    def _build_store(self) -> Chroma:
        """Create the underlying Chroma LangChain object.

        Uses remote HTTP mode when chroma_host is set (Docker / production),
        otherwise falls back to local on-disk persistence (development).
        The embedding function must match whatever was used during indexing.
        """
        embedder = build_embeddings(self._settings)
        if self._settings.chroma_host:
            logger.info(
                "[vector_store] Connecting to remote ChromaDB: host=%s port=%s collection=%s",
                self._settings.chroma_host, self._settings.chroma_port, self._collection_name,
            )
            return Chroma(
                collection_name=self._collection_name,
                host=self._settings.chroma_host,
                port=self._settings.chroma_port,
                ssl=self._settings.chroma_ssl,
                embedding_function=embedder,
            )
        persist_dir = Path(self._settings.chroma_dir)
        persist_dir.mkdir(parents=True, exist_ok=True)
        logger.info(
            "[vector_store] Using local ChromaDB persistence: path=%s collection=%s",
            persist_dir.resolve(), self._collection_name,
        )
        return Chroma(
            collection_name=self._collection_name,
            persist_directory=str(persist_dir),
            embedding_function=embedder,
        )

    def _reinit(self) -> None:
        """Rebuild the store object after the collection was deleted externally.

        ChromaDB raises NotFoundError if you query a collection that no longer
        exists in its database.  Calling this method re-creates the collection
        (get_or_create) so the next add/search succeeds without crashing.
        """
        logger.warning(
            "[vector_store] Collection '%s' not found in ChromaDB — reinitialising (get_or_create)",
            self._collection_name,
        )
        self._store = self._build_store()
        logger.info("[vector_store] Collection '%s' reinitialised", self._collection_name)

    @property
    def collection_name(self) -> str:
        """The ChromaDB collection name this store instance operates on."""
        return self._collection_name

    def add_documents(self, documents: list[Document]) -> int:
        """Embed and index a list of LangChain Documents into ChromaDB.

        Each document must have a 'chunk_id' in its metadata — that value is
        used as the ChromaDB row ID so re-indexing the same content replaces
        rather than duplicates it.  If chunk_id is missing, a random UUID is
        generated as a fallback.

        Returns the number of documents successfully indexed.
        """
        if not documents:
            return 0

        ids = [doc.metadata.get("chunk_id") or str(uuid.uuid4()) for doc in documents]
        logger.info("[vector_store] Embedding/indexing: chunks=%s collection=%s", len(documents), self._collection_name)

        try:
            self._store.add_documents(documents=documents, ids=ids)
        except ChromaNotFoundError:
            # Collection was deleted externally while this store instance was cached.
            # Reinit (get_or_create) then retry once.
            self._reinit()
            self._store.add_documents(documents=documents, ids=ids)

        logger.info("[vector_store] Indexed: chunks=%s collection=%s", len(documents), self._collection_name)
        return len(documents)

    def similarity_search(
        self,
        query: str,
        k: int,
        score_threshold: float | None = None,
        where_filter: dict | None = None,
    ) -> list[tuple[Document, float]]:
        """Find the k most similar chunks to the query using vector cosine similarity.

        Args:
            query: The user's question (embedded on the fly for comparison).
            k: Maximum number of results to return.
            score_threshold: If set, only return results with relevance >= threshold.
                ChromaDB scores range 0.0–1.0; 0.5 is a reasonable default minimum.
            where_filter: ChromaDB metadata filter (e.g. access-control group filter).
                Pass None to search all documents regardless of metadata.

        Returns:
            List of (Document, float) tuples sorted by descending relevance score.
        """
        logger.info(
            "[vector_store] Retrieval: top_k=%s threshold=%s group_filter=%s collection=%s",
            k, score_threshold, bool(where_filter), self._collection_name,
        )
        kwargs: dict = {"query": query, "k": k}
        if where_filter:
            kwargs["filter"] = where_filter
        results = self._store.similarity_search_with_relevance_scores(**kwargs)
        if score_threshold is None:
            logger.info("[vector_store] Retrieved: %s results", len(results))
            return results
        filtered = [r for r in results if r[1] >= score_threshold]
        logger.info("[vector_store] Retrieved: %s results, %s above threshold", len(results), len(filtered))
        return filtered

    def count(self) -> int:
        """Return the total number of chunks currently in this collection.

        Returns 0 if the collection does not exist instead of raising an error.
        Used for health checks and dashboard stats.
        """
        try:
            return self._store._collection.count()
        except ChromaNotFoundError:
            return 0

    def source_counts(self, batch_size: int = 500) -> dict[str, int]:
        """Return chunk counts grouped by source filename.

        Reads all metadata in batches (to avoid memory issues on large collections)
        and counts how many chunks came from each source file.
        Used by the Sources view in the frontend to show document stats.

        Returns a dict like {'HR-Policy.pdf': 42, 'Finance-Guide.docx': 17}.
        """
        try:
            total = self._store._collection.count()
        except ChromaNotFoundError:
            return {}
        counts: Counter[str] = Counter()
        for offset in range(0, total, batch_size):
            response = self._store.get(include=["metadatas"], limit=batch_size, offset=offset)
            for metadata in response.get("metadatas", []):
                source_name = str((metadata or {}).get("source", "unknown"))
                counts[source_name] += 1
        return dict(sorted(counts.items(), key=lambda item: item[0].lower()))

    def delete_by_source(self, source: str, batch_size: int = 500) -> int:
        """Delete all chunks whose metadata source matches the given filename.

        Called when a document is soft-deleted from the UI — removes only its
        chunks from the vector store, leaving other documents untouched.
        Returns the total number of chunks deleted.
        """
        return self._delete_where(where={"source": source}, description=f"source={source}", batch_size=batch_size)

    def delete_by_document_id(self, document_id: str, batch_size: int = 500) -> int:
        """Delete all chunks whose metadata document_id matches the given ID.

        More reliable than delete_by_source because document_id is a stable UUID
        while filenames can collide across uploads.
        Returns the total number of chunks deleted.
        """
        return self._delete_where(
            where={"document_id": document_id},
            description=f"document_id={document_id}",
            batch_size=batch_size,
        )

    def _delete_where(self, where: dict[str, str], description: str, batch_size: int = 500) -> int:
        """Internal helper: delete all chunks whose metadata matches the given key=value pairs.

        ChromaDB 1.5.9 has a bug where collection.get(where=...) silently returns
        0 results even when matching documents exist (same class of bug as $contains
        inside $or returning nothing).  We work around it by fetching all chunks in
        batches with their metadata and filtering in Python — same strategy as the
        ACL fix in retrieval.py.
        """
        deleted = 0
        offset = 0
        while True:
            try:
                response = self._store.get(include=["metadatas"], limit=batch_size, offset=offset)
            except ChromaNotFoundError:
                self._reinit()
                logger.info("[vector_store] Collection did not exist — nothing to delete for %s", description)
                return 0

            ids = response.get("ids") or []
            metadatas = response.get("metadatas") or []

            if not ids:
                break

            # Filter in Python: keep IDs whose metadata matches every key=value in where
            matching_ids = [
                id_
                for id_, meta in zip(ids, metadatas)
                if all((meta or {}).get(k) == v for k, v in where.items())
            ]

            if matching_ids:
                self._store.delete(ids=matching_ids)
                deleted += len(matching_ids)
                logger.info("[vector_store] Deleted %s chunks for %s (total=%s)", len(matching_ids), description, deleted)

            if len(ids) < batch_size:
                break
            offset += batch_size

        if deleted == 0:
            logger.info("[vector_store] No chunks found for %s", description)
        return deleted
