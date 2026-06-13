from pathlib import Path

from app.core.config import Settings
from app.rag.document_parser import MultimodalDocumentParser
from app.services.synthetic_data_service import SyntheticDataService


def test_parser_supports_synthetic_bundle(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "uploads",
        chroma_dir=tmp_path / "chroma",
        synthetic_data_dir=tmp_path / "synthetic",
    )
    generator = SyntheticDataService(settings.synthetic_data_dir)
    files = generator.create_all()
    parser = MultimodalDocumentParser(settings)

    extracted = 0
    for file_path in files:
        docs = parser.parse_file(file_path)
        assert len(docs) > 0
        extracted += len(docs)

    assert extracted > 10

