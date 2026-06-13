from datetime import datetime

from pydantic import BaseModel


class FileIngestionResult(BaseModel):
    document_id: str
    file_name: str
    status: str
    parsed_documents: int
    chunked_documents: int
    message: str


class UploadResponse(BaseModel):
    status: str
    files: list[FileIngestionResult]
    total_chunks_added: int


class VectorStatsResponse(BaseModel):
    collection_name: str
    total_chunks: int


class DocumentFileSummary(BaseModel):
    document_id: str
    file_name: str
    content_type: str | None
    size_bytes: int
    status: str
    is_synthetic: bool
    parsed_documents: int
    chunked_documents: int
    allowed_groups: str
    created_at: datetime
    indexed_at: datetime | None


class DocumentListResponse(BaseModel):
    documents: list[DocumentFileSummary]


class DocumentDeleteResponse(BaseModel):
    document_id: str
    file_name: str
    deleted_chunks: int
    status: str
