import argparse

from app.core.config import get_settings
from app.db.session import get_db_session, init_db
from app.rag.vector_store import ChromaVectorStore
from app.services.document_repository import DocumentRepository
from app.services.ingestion_service import IngestionService
from app.services.object_storage import build_object_storage


def _print_sources(store: ChromaVectorStore) -> None:
    counts = store.source_counts()
    total = sum(counts.values())
    print(f"Vector chunks total: {total}")
    if not counts:
        print("No chunks found.")
        return
    print("Chunks by source:")
    for source, count in counts.items():
        print(f"- {source}: {count}")


def _print_documents(service: IngestionService) -> None:
    listing = service.list_documents().documents
    if not listing:
        print("No documents tracked in metadata DB.")
        return

    print(f"Tracked documents: {len(listing)}")
    for doc in listing:
        print(
            f"- id={doc.document_id} | file={doc.file_name} | status={doc.status} "
            f"| synthetic={doc.is_synthetic} | chunks={doc.chunked_documents}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="File-wise cleanup utility for Chroma vectors + MinIO objects + Postgres metadata."
    )
    parser.add_argument("--list", action="store_true", help="List chunks grouped by source filename.")
    parser.add_argument("--list-files", action="store_true", help="List tracked file records from metadata DB.")
    parser.add_argument(
        "--delete-document-id",
        action="append",
        default=[],
        help="Delete by document id. Can be repeated.",
    )
    parser.add_argument(
        "--delete-file-name",
        action="append",
        default=[],
        help="Delete all active records matching file name. Can be repeated.",
    )
    parser.add_argument(
        "--delete-synthetic",
        action="store_true",
        help="Delete all files marked synthetic from metadata DB and their vectors/objects.",
    )
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt.")
    args = parser.parse_args()

    settings = get_settings()
    init_db()
    vector_store = ChromaVectorStore(settings)
    service = IngestionService(
        settings=settings,
        vector_store=vector_store,
        object_storage=build_object_storage(settings),
        repository_factory=get_db_session,
    )

    if not any([args.list, args.list_files, args.delete_document_id, args.delete_file_name, args.delete_synthetic]):
        parser.print_help()
        return

    if args.list:
        _print_sources(vector_store)
    if args.list_files:
        _print_documents(service)

    delete_ids: list[str] = list(args.delete_document_id)

    with get_db_session() as session:
        repo = DocumentRepository(session)
        records = repo.list_documents()
        if args.delete_file_name:
            names = {name.strip() for name in args.delete_file_name if name.strip()}
            delete_ids.extend([record.id for record in records if record.file_name in names])
        if args.delete_synthetic:
            delete_ids.extend([record.id for record in records if record.is_synthetic])

    delete_ids = list(dict.fromkeys(delete_ids))
    if not delete_ids:
        return

    if not args.yes:
        print("Document IDs selected for deletion:")
        for document_id in delete_ids:
            print(f"- {document_id}")
        answer = input("Proceed with deletion? [y/N]: ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Cancelled.")
            return

    total_chunks = 0
    for document_id in delete_ids:
        try:
            result = service.delete_document(document_id)
            total_chunks += result.deleted_chunks
            print(
                f"Deleted document_id={result.document_id} "
                f"file={result.file_name} chunks={result.deleted_chunks}"
            )
        except KeyError as exc:
            print(str(exc))

    print(f"Total deleted chunks: {total_chunks}")
    _print_documents(service)
    _print_sources(vector_store)


if __name__ == "__main__":
    main()
