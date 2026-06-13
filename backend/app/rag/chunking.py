import hashlib
import logging

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import Settings

logger = logging.getLogger(__name__)


class DocumentChunker:
    def __init__(self, settings: Settings) -> None:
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
        logger.info("Chunking started: input_documents=%s", len(documents))
        chunks = self.splitter.split_documents(documents)
        for index, chunk in enumerate(chunks):
            chunk.metadata["chunk_index"] = index
            source = chunk.metadata.get("source_path", chunk.metadata.get("source", "unknown"))
            page = chunk.metadata.get("page", "na")
            fingerprint = f"{source}|{page}|{chunk.page_content.strip()}".encode("utf-8")
            chunk.metadata["chunk_id"] = hashlib.sha256(fingerprint).hexdigest()
        logger.info("Chunking completed: produced_chunks=%s", len(chunks))
        return chunks
