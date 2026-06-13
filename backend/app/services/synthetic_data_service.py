from pathlib import Path

import pandas as pd
from docx import Document as DocxDocument
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle


class SyntheticDataService:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create_all(self) -> list[Path]:
        paths: list[Path] = []
        paths.extend(
            [
                self._create_text_file(),
                self._create_csv_file(),
                self._create_excel_file(),
                self._create_word_with_nested_table(),
                self._create_pdf_with_tables(),
                self._create_image_with_tabular_text(),
                self._create_scanned_pdf(),
            ]
        )
        return paths

    def _create_text_file(self) -> Path:
        path = self.base_dir / "knowledge_base.txt"
        content = """
RAG Program Handbook

Escalation policy:
- P1 incidents require acknowledgement in 10 minutes.
- P2 incidents require acknowledgement in 30 minutes.
- P3 incidents require acknowledgement in 2 hours.

Business continuity owner: Alex Johnson.
"""
        path.write_text(content.strip(), encoding="utf-8")
        return path

    def _create_csv_file(self) -> Path:
        path = self.base_dir / "incident_sla.csv"
        df = pd.DataFrame(
            [
                {"priority": "P1", "ack_time_minutes": 10, "resolution_target_hours": 4},
                {"priority": "P2", "ack_time_minutes": 30, "resolution_target_hours": 12},
                {"priority": "P3", "ack_time_minutes": 120, "resolution_target_hours": 48},
            ]
        )
        df.to_csv(path, index=False)
        return path

    def _create_excel_file(self) -> Path:
        path = self.base_dir / "quarterly_metrics.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            pd.DataFrame(
                [
                    {"region": "NA", "revenue_musd": 12.5, "margin_pct": 38.1},
                    {"region": "EMEA", "revenue_musd": 9.2, "margin_pct": 34.8},
                    {"region": "APAC", "revenue_musd": 8.6, "margin_pct": 33.2},
                ]
            ).to_excel(writer, sheet_name="Revenue", index=False)
            pd.DataFrame(
                [
                    {"team": "Support", "csat": 4.6, "tickets": 1240},
                    {"team": "Platform", "csat": 4.3, "tickets": 860},
                    {"team": "Sales Engineering", "csat": 4.7, "tickets": 430},
                ]
            ).to_excel(writer, sheet_name="CustomerOps", index=False)
        return path

    def _create_word_with_nested_table(self) -> Path:
        path = self.base_dir / "operations_playbook.docx"
        doc = DocxDocument()
        doc.add_heading("Operations Playbook", level=1)
        doc.add_paragraph("This document includes a nested table to validate complex parsing paths.")

        table = doc.add_table(rows=2, cols=2)
        table.style = "Table Grid"
        table.cell(0, 0).text = "Process"
        table.cell(0, 1).text = "Details"
        table.cell(1, 0).text = "Escalation Matrix"
        cell = table.cell(1, 1)
        nested = cell.add_table(rows=3, cols=2)
        nested.style = "Table Grid"
        nested.cell(0, 0).text = "Level"
        nested.cell(0, 1).text = "Owner"
        nested.cell(1, 0).text = "L1"
        nested.cell(1, 1).text = "On-call Analyst"
        nested.cell(2, 0).text = "L2"
        nested.cell(2, 1).text = "Site Reliability Engineer"
        doc.save(path)
        return path

    def _create_pdf_with_tables(self) -> Path:
        path = self.base_dir / "service_catalog.pdf"
        c = canvas.Canvas(str(path), pagesize=A4)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(2 * cm, 27 * cm, "Service Catalog")
        c.setFont("Helvetica", 10)
        c.drawString(2 * cm, 26.2 * cm, "Synthetic PDF with table and nested row values.")

        data = [
            ["Service", "Tier", "Monthly Cost", "SLA"],
            ["Knowledge Search", "Gold", "$1200", "99.95%"],
            ["Invoice OCR", "Silver", "$600", "99.5%"],
            ["Analytics API", "Bronze", "$300", "99.0%"],
        ]
        table = Table(data, colWidths=[4 * cm, 3 * cm, 4 * cm, 4 * cm])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ]
            )
        )
        table.wrapOn(c, 2 * cm, 19 * cm)
        table.drawOn(c, 2 * cm, 21 * cm)

        c.drawString(
            2 * cm,
            19.7 * cm,
            "Nested attributes: Knowledge Search -> features: [semantic_ranker, pii_filtering, table_reasoning].",
        )
        c.save()
        return path

    def _create_image_with_tabular_text(self) -> Path:
        path = self.base_dir / "vendor_matrix.png"
        image = Image.new("RGB", (1200, 700), color=(250, 250, 250))
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default()

        lines = [
            "Vendor Matrix",
            "Vendor | Region | Score",
            "AetherAI | US | 91",
            "Nimbus Labs | EU | 88",
            "QuantForge | APAC | 86",
        ]
        y = 40
        for line in lines:
            draw.text((40, y), line, fill=(20, 20, 20), font=font)
            y += 48

        draw.rectangle([30, 20, 1150, 340], outline=(30, 30, 30), width=2)
        image.save(path)
        return path

    def _create_scanned_pdf(self) -> Path:
        image_path = self.base_dir / "scan_payload.png"
        pdf_path = self.base_dir / "scanned_policy.pdf"

        image = Image.new("RGB", (1400, 1800), color=(255, 255, 255))
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default()

        lines = [
            "Scanned Incident Policy",
            "If incident severity is P1, call bridge within 5 minutes.",
            "If incident severity is P2, notify service owner within 20 minutes.",
            "Table: Priority | Ack | Resolve",
            "P1 | 10m | 4h",
            "P2 | 30m | 12h",
            "P3 | 120m | 48h",
        ]
        y = 80
        for line in lines:
            draw.text((80, y), line, fill=(0, 0, 0), font=font)
            y += 80

        draw.rectangle([70, 60, 1320, y + 40], outline=(0, 0, 0), width=3)
        image.save(image_path)

        c = canvas.Canvas(str(pdf_path), pagesize=A4)
        c.drawImage(str(image_path), 1.4 * cm, 1.5 * cm, width=18 * cm, height=25 * cm)
        c.save()
        return pdf_path

