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
    def __init__(self, settings: Settings, collection_name: str | None = None) -> None:
        self._settings = settings
        self._collection_name = collection_name or settings.chroma_collection_name
        self._store = self._build_store()

    def _build_store(self) -> Chroma:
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
        """Rebuild the Chroma store object. Called when ChromaDB returns NotFoundError,
        which happens if the collection was deleted externally while this instance was cached."""
        logger.warning(
            "[vector_store] Collection '%s' not found in ChromaDB — reinitialising (get_or_create)",
            self._collection_name,
        )
        self._store = self._build_store()
        logger.info("[vector_store] Collection '%s' reinitialised", self._collection_name)

    @property
    def collection_name(self) -> str:
        return self._collection_name

    def add_documents(self, documents: list[Document]) -> int:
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
        try:
            return self._store._collection.count()
        except ChromaNotFoundError:
            return 0

    def source_counts(self, batch_size: int = 500) -> dict[str, int]:
        """Return chunk counts grouped by metadata source filename."""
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
        return self._delete_where(where={"source": source}, description=f"source={source}", batch_size=batch_size)

    def delete_by_document_id(self, document_id: str, batch_size: int = 500) -> int:
        return self._delete_where(
            where={"document_id": document_id},
            description=f"document_id={document_id}",
            batch_size=batch_size,
        )

    def _delete_where(self, where: dict[str, str], description: str, batch_size: int = 500) -> int:
        deleted = 0
        while True:
            try:
                response = self._store.get(where=where, include=[], limit=batch_size, offset=0)
            except ChromaNotFoundError:
                # Collection was deleted externally. Reinit so add_documents works next.
                self._reinit()
                logger.info("[vector_store] Collection did not exist — nothing to delete for %s", description)
                return 0

            ids = response.get("ids", []) or []
            if not ids:
                break

            self._store.delete(ids=ids)
            deleted += len(ids)
            logger.info("[vector_store] Deleted %s chunks for %s (total=%s)", len(ids), description, deleted)

            if len(ids) < batch_size:
                break

        if deleted == 0:
            logger.info("[vector_store] No chunks found for %s", description)
        return deleted
