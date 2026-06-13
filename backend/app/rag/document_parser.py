import json
import logging
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd
import pymupdf
import pytesseract
from docx import Document as DocxDocument
from langchain_core.documents import Document
from PIL import Image

from app.core.config import Settings

logger = logging.getLogger(__name__)


class MultimodalDocumentParser:
    """Parses heterogeneous enterprise documents into LangChain Documents."""

    image_ext = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
    tabular_ext = {".csv", ".tsv", ".xlsx", ".xls"}
    text_ext = {".txt", ".md", ".json", ".yaml", ".yml", ".html", ".xml"}
    word_ext = {".docx", ".doc"}

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._rapid_ocr = None

    def parse_file(self, file_path: Path) -> list[Document]:
        extension = file_path.suffix.lower()
        if extension == ".pdf":
            return self._parse_pdf(file_path)
        if extension in self.image_ext:
            return self._parse_image(file_path)
        if extension in self.word_ext:
            return self._parse_word(file_path)
        if extension in self.tabular_ext:
            return self._parse_tabular(file_path)
        if extension in self.text_ext:
            return self._parse_text(file_path)
        raise ValueError(f"Unsupported file type: {extension}")

    def _base_metadata(self, file_path: Path, parser: str) -> dict[str, str | int]:
        return {
            "source": file_path.name,
            "source_path": str(file_path.resolve()),
            "file_type": file_path.suffix.lower(),
            "parser": parser,
        }

    def _parse_pdf(self, file_path: Path) -> list[Document]:
        documents: list[Document] = []

        unstructured_docs = self._parse_pdf_with_unstructured(file_path)
        documents.extend(unstructured_docs)

        pymupdf_docs = self._parse_pdf_with_pymupdf(file_path)
        documents.extend(pymupdf_docs)

        if self.settings.enable_ocr_fallback and not self._has_meaningful_text(documents):
            logger.info("No meaningful PDF text found. Running OCR fallback for %s", file_path.name)
            documents.extend(self._parse_pdf_with_ocr(file_path))

        if not documents:
            raise ValueError(f"No content extracted from PDF: {file_path.name}")

        return self._deduplicate_documents(documents)

    def _parse_pdf_with_unstructured(self, file_path: Path) -> list[Document]:
        try:
            from unstructured.partition.pdf import partition_pdf
        except Exception as exc:
            logger.warning("unstructured partition_pdf unavailable: %s", exc)
            return []

        try:
            elements = partition_pdf(
                filename=str(file_path),
                strategy="hi_res",
                infer_table_structure=True,
                extract_images_in_pdf=False,
                ocr_languages=self.settings.ocr_languages,
            )
        except Exception as exc:
            logger.warning("unstructured PDF parsing failed for %s: %s", file_path.name, exc)
            return []

        docs: list[Document] = []
        for idx, element in enumerate(elements):
            text = (getattr(element, "text", "") or "").strip()
            if not text:
                continue

            element_type = getattr(element, "category", element.__class__.__name__)
            metadata = self._base_metadata(file_path, "unstructured_pdf")
            metadata["element_index"] = idx
            metadata["element_type"] = str(element_type)

            element_meta = getattr(element, "metadata", None)
            page_number = getattr(element_meta, "page_number", None)
            if page_number:
                metadata["page"] = int(page_number)

            docs.append(Document(page_content=text, metadata=metadata))

            # Keep HTML table representation when available to preserve nested structures.
            html_candidate = getattr(element_meta, "text_as_html", None) or getattr(
                element, "text_as_html", None
            )
            if element_type and str(element_type).lower() == "table" and html_candidate:
                html_str = str(html_candidate)
                table_metadata = dict(metadata)
                table_metadata["representation"] = "html"
                docs.append(Document(page_content=html_str, metadata=table_metadata))

                # Convert the HTML to nested markdown so inner tables appear as
                # indented markdown blocks rather than raw HTML tags — more useful
                # for LLM retrieval than the raw HTML string.
                nested_md = self._html_table_to_markdown(html_str)
                if nested_md:
                    md_metadata = dict(metadata)
                    md_metadata["representation"] = "nested_markdown"
                    docs.append(Document(page_content=nested_md, metadata=md_metadata))

        return docs

    def _html_table_to_markdown(self, html_text: str) -> str:
        """Convert an HTML table string to nested markdown via BeautifulSoup.

        Falls back silently if BeautifulSoup is not installed (it ships with
        unstructured, so it is available whenever this code path is reached).
        """
        try:
            from bs4 import BeautifulSoup
        except Exception:
            return ""
        try:
            soup = BeautifulSoup(html_text, "html.parser")
            table = soup.find("table")
            if not table:
                return ""
            return self._bs4_table_to_markdown(table, depth=0)
        except Exception:
            return ""

    def _bs4_table_to_markdown(self, table: Any, depth: int = 0) -> str:
        """Recursively render a bs4 table element as indented markdown.

        For each cell, any nested <table> is detached from the cell first so
        get_text() returns only the cell's own content, then the nested table
        is rendered recursively at depth+1 and appended below the cell text.
        """
        indent = "  " * depth
        # Collect rows from direct children first; fall back to a full search
        # so that rows inside <thead>/<tbody>/<tfoot> wrappers are also found.
        rows = table.find_all("tr", recursive=False) or table.find_all("tr")

        lines: list[str] = []
        for row_idx, row in enumerate(rows):
            cells: list[str] = []
            for cell in row.find_all(["td", "th"], recursive=False):
                nested = cell.find("table")
                if nested:
                    # Detach nested table before reading cell text to avoid
                    # mixing parent-cell text with nested-table text.
                    nested.extract()
                    cell_text = cell.get_text(separator=" ").replace("\n", " ").strip()
                    nested_md = self._bs4_table_to_markdown(nested, depth + 1)
                    cell_text = f"{cell_text}\n{nested_md}".strip() if cell_text else nested_md
                else:
                    cell_text = cell.get_text(separator=" ").replace("\n", " ").strip()
                cells.append(cell_text)

            if not cells:
                continue
            if row_idx == 0:
                lines.append(indent + "| " + " | ".join(cells) + " |")
                lines.append(indent + "| " + " | ".join(["---"] * len(cells)) + " |")
            else:
                lines.append(indent + "| " + " | ".join(cells) + " |")

        return "\n".join(lines)

    def _parse_pdf_with_pymupdf(self, file_path: Path) -> list[Document]:
        docs: list[Document] = []
        with pymupdf.open(file_path) as doc:
            for page_index, page in enumerate(doc, start=1):
                page_text = page.get_text("text").strip()
                if page_text:
                    metadata = self._base_metadata(file_path, "pymupdf_text")
                    metadata["page"] = page_index
                    docs.append(Document(page_content=page_text, metadata=metadata))

                try:
                    tables = page.find_tables()
                    # Nested tables (bbox fully inside another table's bbox) are rendered
                    # inline within their parent cell; skip them as standalone documents
                    # to avoid duplicating their content.
                    nested_indices = self._find_nested_table_indices(tables.tables)
                    for table_index, table in enumerate(tables.tables):
                        if table_index in nested_indices:
                            continue
                        markdown = self._render_pymupdf_table(table, tables.tables)
                        if not markdown.strip():
                            continue
                        metadata = self._base_metadata(file_path, "pymupdf_table")
                        metadata["page"] = page_index
                        metadata["table_index"] = table_index
                        docs.append(Document(page_content=markdown, metadata=metadata))
                except Exception:
                    # Table extraction support varies by PyMuPDF version and PDF structure.
                    continue
        return docs

    def _find_nested_table_indices(self, tables: list) -> set[int]:
        """Return indices of tables whose bbox is fully contained within another table's bbox."""
        nested: set[int] = set()
        for i, outer in enumerate(tables):
            for j, inner in enumerate(tables):
                if i != j and self._bbox_contains(outer.bbox, inner.bbox):
                    nested.add(j)
        return nested

    def _bbox_contains(self, outer: tuple, inner: tuple) -> bool:
        """True when the inner rectangle is fully enclosed by the outer rectangle."""
        return (
            outer[0] <= inner[0] and outer[1] <= inner[1]
            and outer[2] >= inner[2] and outer[3] >= inner[3]
        )

    def _render_pymupdf_table(self, table: Any, all_tables: list, depth: int = 0) -> str:
        """Render a PyMuPDF table as markdown, recursing into nested tables.

        For each cell, checks whether any child table's bbox falls within the cell's
        bbox. If so, that child is rendered recursively and embedded below the cell's
        own text, indented by depth level so the nesting is visually distinct.
        """
        rows = table.extract()
        if not rows:
            return ""

        indent = "  " * depth
        col_count = getattr(table, "col_count", max(len(r) for r in rows))

        # Child tables are those whose entire bbox sits inside this table's bbox.
        child_tables = [
            t for t in all_tables
            if t is not table and self._bbox_contains(table.bbox, t.bbox)
        ]

        lines: list[str] = []
        for row_idx, row in enumerate(rows):
            cells: list[str] = []
            for col_idx, cell_val in enumerate(row):
                cell_text = str(cell_val or "").replace("\n", " ").strip()

                # table.cells is a flat list of (x0,y0,x1,y1) bboxes in row-major order.
                # When a child table's bbox is contained within this cell's bbox, embed
                # its markdown recursively so the nested structure is preserved.
                if child_tables:
                    flat_idx = row_idx * col_count + col_idx
                    cell_boxes = getattr(table, "cells", [])
                    if flat_idx < len(cell_boxes) and cell_boxes[flat_idx]:
                        for child in child_tables:
                            if self._bbox_contains(cell_boxes[flat_idx], child.bbox):
                                nested_md = self._render_pymupdf_table(child, all_tables, depth + 1)
                                if nested_md:
                                    cell_text = f"{cell_text}\n{nested_md}".strip()

                cells.append(cell_text)

            if row_idx == 0:
                # First extracted row is treated as the header.
                lines.append(indent + "| " + " | ".join(cells) + " |")
                lines.append(indent + "| " + " | ".join(["---"] * len(cells)) + " |")
            else:
                lines.append(indent + "| " + " | ".join(cells) + " |")

        return "\n".join(lines)

    def _parse_pdf_with_ocr(self, file_path: Path) -> list[Document]:
        docs: list[Document] = []
        with pymupdf.open(file_path) as doc:
            for page_index, page in enumerate(doc, start=1):
                pix = page.get_pixmap(dpi=300)
                image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                text = self._extract_text_from_image(image)
                if not text:
                    continue
                metadata = self._base_metadata(file_path, "ocr_pdf")
                metadata["page"] = page_index
                docs.append(Document(page_content=text, metadata=metadata))
        return docs

    def _parse_image(self, file_path: Path) -> list[Document]:
        docs = self._parse_image_with_unstructured(file_path)
        if docs:
            return docs

        image = Image.open(file_path)
        text = self._extract_text_from_image(image)
        if not text:
            raise ValueError(
                f"No text extracted from image {file_path.name}. "
                "Install Tesseract or rapidocr-onnxruntime for OCR support."
            )

        metadata = self._base_metadata(file_path, "ocr_image")
        return [Document(page_content=text, metadata=metadata)]

    def _parse_image_with_unstructured(self, file_path: Path) -> list[Document]:
        try:
            from unstructured.partition.image import partition_image
        except Exception as exc:
            logger.warning("unstructured partition_image unavailable: %s", exc)
            return []

        try:
            elements = partition_image(
                filename=str(file_path),
                strategy="hi_res",
                infer_table_structure=True,
                ocr_languages=self.settings.ocr_languages,
            )
        except Exception as exc:
            logger.warning("unstructured image parsing failed for %s: %s", file_path.name, exc)
            return []

        docs: list[Document] = []
        for idx, element in enumerate(elements):
            text = (getattr(element, "text", "") or "").strip()
            if not text:
                continue
            metadata = self._base_metadata(file_path, "unstructured_image")
            metadata["element_index"] = idx
            metadata["element_type"] = str(getattr(element, "category", "unknown"))
            docs.append(Document(page_content=text, metadata=metadata))

        return docs

    def _parse_word(self, file_path: Path) -> list[Document]:
        if file_path.suffix.lower() == ".doc":
            # Legacy .doc files are best handled through unstructured/LibreOffice conversion.
            return self._parse_doc_with_unstructured(file_path)

        document = DocxDocument(file_path)
        docs: list[Document] = []

        paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        if paragraphs:
            metadata = self._base_metadata(file_path, "python-docx_paragraphs")
            docs.append(Document(page_content="\n".join(paragraphs), metadata=metadata))

        for table_index, table in enumerate(document.tables):
            table_text = self._flatten_docx_table(table)
            if not table_text.strip():
                continue
            metadata = self._base_metadata(file_path, "python-docx_table")
            metadata["table_index"] = table_index
            docs.append(Document(page_content=table_text, metadata=metadata))

        if not docs:
            raise ValueError(f"No readable content found in Word document {file_path.name}")
        return docs

    def _parse_doc_with_unstructured(self, file_path: Path) -> list[Document]:
        try:
            from unstructured.partition.auto import partition
        except Exception as exc:
            raise RuntimeError(
                "Legacy .doc support requires unstructured with optional system dependencies."
            ) from exc

        elements = partition(filename=str(file_path))
        docs: list[Document] = []
        for idx, element in enumerate(elements):
            text = (getattr(element, "text", "") or "").strip()
            if not text:
                continue
            metadata = self._base_metadata(file_path, "unstructured_doc")
            metadata["element_index"] = idx
            docs.append(Document(page_content=text, metadata=metadata))
        return docs

    def _parse_tabular(self, file_path: Path) -> list[Document]:
        extension = file_path.suffix.lower()
        docs: list[Document] = []

        if extension in {".csv", ".tsv"}:
            sep = "\t" if extension == ".tsv" else ","
            df = pd.read_csv(file_path, sep=sep, keep_default_na=False)
            docs.extend(self._dataframe_to_docs(file_path, df, sheet_name="default"))
            return docs

        excel_file = pd.ExcelFile(file_path)
        for sheet in excel_file.sheet_names:
            df = pd.read_excel(file_path, sheet_name=sheet, keep_default_na=False)
            docs.extend(self._dataframe_to_docs(file_path, df, sheet_name=sheet))
        return docs

    def _dataframe_to_docs(self, file_path: Path, df: pd.DataFrame, sheet_name: str) -> list[Document]:
        if df.empty:
            return []

        docs: list[Document] = []
        metadata = self._base_metadata(file_path, "pandas_table")
        metadata["sheet"] = sheet_name

        markdown = self._dataframe_to_markdown(df)
        docs.append(Document(page_content=markdown, metadata=metadata))

        # JSON orientation preserves nested/object fields frequently found in enterprise sheets.
        json_payload = df.to_json(orient="records", force_ascii=False)
        json_meta = dict(metadata)
        json_meta["representation"] = "json_records"
        docs.append(Document(page_content=json_payload, metadata=json_meta))
        return docs

    def _dataframe_to_markdown(self, df: pd.DataFrame) -> str:
        headers = [str(col).replace("\n", " ").strip() for col in df.columns]
        divider = ["---"] * len(headers)
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(divider) + " |",
        ]
        for _, row in df.iterrows():
            values = [str(value).replace("\n", " ").strip() for value in row.tolist()]
            lines.append("| " + " | ".join(values) + " |")
        return "\n".join(lines)

    def _parse_text(self, file_path: Path) -> list[Document]:
        content = file_path.read_text(encoding="utf-8", errors="ignore").strip()
        if not content:
            raise ValueError(f"No text extracted from {file_path.name}")

        if file_path.suffix.lower() == ".json":
            try:
                parsed = json.loads(content)
                content = json.dumps(parsed, indent=2, ensure_ascii=False)
            except json.JSONDecodeError:
                pass

        metadata = self._base_metadata(file_path, "plain_text")
        return [Document(page_content=content, metadata=metadata)]

    def _flatten_docx_table(self, table: Any, depth: int = 0) -> str:
        lines: list[str] = []
        indent = "  " * depth
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                parts = [paragraph.text.strip() for paragraph in cell.paragraphs if paragraph.text.strip()]
                cell_text = " | ".join(parts) if parts else ""

                # Recursively extract nested tables.
                nested_tables = []
                for nested in cell.tables:
                    nested_tables.append(self._flatten_docx_table(nested, depth=depth + 1))
                if nested_tables:
                    nested_block = "\n".join(nested_tables)
                    cell_text = f"{cell_text}\n{nested_block}".strip()
                cells.append(cell_text)

            lines.append(f"{indent}| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    def _has_meaningful_text(self, documents: Iterable[Document]) -> bool:
        combined = " ".join(doc.page_content.strip() for doc in documents if doc.page_content.strip())
        return len(combined) > 40

    def _deduplicate_documents(self, documents: list[Document]) -> list[Document]:
        seen: set[tuple[str, str]] = set()
        unique_docs: list[Document] = []
        for doc in documents:
            key = (doc.metadata.get("source", ""), doc.page_content.strip())
            if key in seen:
                continue
            seen.add(key)
            unique_docs.append(doc)
        return unique_docs

    def _extract_text_from_image(self, image: Image.Image) -> str:
        tesseract_text = ""
        try:
            tesseract_text = pytesseract.image_to_string(
                image, lang=self.settings.ocr_languages
            ).strip()
        except Exception as exc:
            logger.warning("Tesseract OCR not available or failed: %s", exc)

        if tesseract_text:
            return tesseract_text

        try:
            from rapidocr_onnxruntime import RapidOCR

            if self._rapid_ocr is None:
                self._rapid_ocr = RapidOCR()
            result, _ = self._rapid_ocr(np.array(image))
            if not result:
                return ""
            lines = [line[1] for line in result if len(line) >= 2 and isinstance(line[1], str)]
            return "\n".join(lines).strip()
        except Exception as exc:
            logger.warning("RapidOCR fallback failed: %s", exc)
            return ""
