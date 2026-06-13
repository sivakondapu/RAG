import hashlib
import logging

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import Settings

logger = logging.getLogger(__name__)


class DocumentChunker:
    """Splits parsed documents into fixed-size chunks ready for embedding.

    Why chunking matters: embedding models have a token limit (~8k), and
    similarity search works best when each chunk is about one coherent idea.
    Chunks that are too big lose focus; chunks that are too small lose context.
    The default 900-char size with 180-char overlap is a good balance for
    enterprise policy documents.
    """

    def __init__(self, settings: Settings) -> None:
        """Set up the splitter with project-wide chunk size and overlap settings.

        The separator list tells the splitter where to prefer cutting:
        prefer section headers (##, ###) > blank lines > single newlines >
        sentence ends > commas > spaces > character-level as a last resort.
        This keeps conceptually related sentences together.
        """
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            separators=[
                "\n## ",
                "\n### ",
                "\n\n",
                "\n",
                ". ",
                ", ",
                " ",
                "",
            ],
        )

    def chunk_documents(self, documents: list[Document]) -> list[Document]:
        """Split a list of parsed documents into smaller chunks for indexing.

        Each chunk gets two extra metadata fields:
          - chunk_index: sequential position across all chunks from this file
          - chunk_id: SHA-256 hash of (source_path | page | text) used as the
            ChromaDB primary key. Identical content from the same source always
            produces the same ID, enabling safe re-indexing without duplicates.

        Returns the flat list of all chunks across all input documents.
        """
        logger.info("Chunking started: input_documents=%s", len(documents))
        chunks = self.splitter.split_documents(documents)
        for index, chunk in enumerate(chunks):
            chunk.metadata["chunk_index"] = index
            source = chunk.metadata.get("source_path", chunk.metadata.get("source", "unknown"))
            page = chunk.metadata.get("page", "na")
            # Hash the content so the same chunk always gets the same ID.
            # This makes re-indexing idempotent — ChromaDB replaces rather than duplicates.
            fingerprint = f"{source}|{page}|{chunk.page_content.strip()}".encode("utf-8")
            chunk.metadata["chunk_id"] = hashlib.sha256(fingerprint).hexdigest()
        logger.info("Chunking completed: produced_chunks=%s", len(chunks))
        return chunks
