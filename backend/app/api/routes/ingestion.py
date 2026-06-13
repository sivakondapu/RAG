from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.api.deps import get_current_user, get_ingestion_service, get_vector_store
from app.core.auth import CurrentUser
from app.core.config import get_settings
from app.schemas.ingestion import (
    DocumentDeleteResponse,
    DocumentListResponse,
    UploadResponse,
    VectorStatsResponse,
)
from app.services.ingestion_service import IngestionService
from app.services.synthetic_data_service import SyntheticDataService

router = APIRouter(prefix="/documents", tags=["ingestion"])


@router.post("/upload", response_model=UploadResponse)
async def upload_documents(
    files: list[UploadFile] = File(...),
    department: str = Form(default="general"),
    allowed_groups: str = Form(
        default="*",
        description=(
            "Comma-separated Clerk group names that may access this document. "
            "Use '*' (default) to make the document visible to all authenticated users."
        ),
    ),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> UploadResponse:
    """Upload files for a given department.

    Files are uploaded to the corresponding MinIO bucket, which triggers a
    webhook that queues them for async ingestion into ChromaDB.

    department values: general | hr | finance | legal | it |
                       compliance | travel | procurement | admin
    """
    return await ingestion_service.ingest_upload_files(
        files, department=department, allowed_groups=allowed_groups
    )


@router.post("/index-synthetic", response_model=UploadResponse)
def index_synthetic_data(
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> UploadResponse:
    settings = get_settings()
    generator = SyntheticDataService(settings.synthetic_data_dir)
    paths = generator.create_all()
    return ingestion_service.ingest_file_paths([Path(path) for path in paths], is_synthetic=True)


@router.get("/stats", response_model=VectorStatsResponse)
def vector_stats(
    vector_store=Depends(get_vector_store),
    current_user: CurrentUser = Depends(get_current_user),
) -> VectorStatsResponse:
    return VectorStatsResponse(
        collection_name=vector_store.collection_name,
        total_chunks=vector_store.count(),
    )


@router.get("/files", response_model=DocumentListResponse)
def list_documents(
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> DocumentListResponse:
    return ingestion_service.list_documents()


@router.get("/files/{document_id}/download")
def download_document(
    document_id: str,
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    try:
        record, payload = ingestion_service.download_document_bytes(document_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    media_type = record.content_type or "application/octet-stream"
    headers = {"Content-Disposition": f'inline; filename="{record.file_name}"'}
    return Response(content=payload, media_type=media_type, headers=headers)


@router.delete("/files/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(
    document_id: str,
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> DocumentDeleteResponse:
    try:
        return ingestion_service.delete_document(document_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
