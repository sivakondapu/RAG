import shutil
from pathlib import Path

from app.core.config import Settings
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Base
from app.rag.llm import build_llm_backend
from app.rag.vector_store import ChromaVectorStore
from app.schemas.chat import ChatQueryRequest
from app.services.chat_service import ChatService
from app.services.ingestion_service import IngestionService
from app.services.object_storage import build_object_storage
from app.services.synthetic_data_service import SyntheticDataService


def main() -> None:
    runtime_dir = Path("data/sanity_runtime")
    if runtime_dir.exists():
        shutil.rmtree(runtime_dir)

    settings = Settings(
        data_dir=runtime_dir,
        upload_dir=runtime_dir / "uploads",
        chroma_dir=runtime_dir / "chroma",
        synthetic_data_dir=runtime_dir / "synthetic",
        local_object_dir=runtime_dir / "objects",
        database_url=f"sqlite:///{(runtime_dir / 'rag.db').as_posix()}",
        chroma_host=None,
        chroma_collection_name="sanity_runtime_docs",
    )
    synthetic_service = SyntheticDataService(settings.synthetic_data_dir)
    generated_files = synthetic_service.create_all()

    engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def get_local_session() -> Session:
        return session_factory()

    vector_store = ChromaVectorStore(settings)
    ingestion = IngestionService(
        settings=settings,
        vector_store=vector_store,
        object_storage=build_object_storage(settings),
        repository_factory=get_local_session,
    )
    llm = build_llm_backend(settings)
    chat = ChatService(settings=settings, vector_store=vector_store, llm_backend=llm)

    ingestion_summary = ingestion.ingest_file_paths(generated_files, is_synthetic=True)
    print("Ingestion summary:")
    for item in ingestion_summary.files:
        print(
            f"- {item.file_name}: {item.status} "
            f"(parsed={item.parsed_documents}, chunks={item.chunked_documents})"
        )
    print(f"Total chunks added: {ingestion_summary.total_chunks_added}")

    queries = [
        "What is the P1 acknowledgement SLA?",
        "Which region has the highest revenue in the quarterly metrics?",
        "List services from the service catalog table.",
    ]
    for q in queries:
        print("\n" + "=" * 90)
        print(f"Question: {q}")
        response = chat.query(ChatQueryRequest(question=q, top_k=6))
        print(f"Mode: {response.llm_mode}, retrieved_chunks={response.retrieved_chunks}")
        print("Answer:")
        print(response.answer[:1200])
        print("Sources:")
        for src in response.sources[:4]:
            print(f"  - {src.source} (score={src.score:.3f}, page={src.page})")


if __name__ == "__main__":
    main()
