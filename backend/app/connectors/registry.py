"""Connector registry — maps each department to its list of source connectors.

To add a new source (SharePoint, Confluence, Google Drive):
1. Create a new connector class in app/connectors/ implementing BaseConnector.
2. Import it here and append an instance to the relevant department list.
"""

from __future__ import annotations

from app.connectors.base import BaseConnector
from app.connectors.minio_connector import MinIOConnector

CONNECTOR_REGISTRY: dict[str, list[BaseConnector]] = {
    "hr":          [MinIOConnector("hr",          "hr-documents")],
    "finance":     [MinIOConnector("finance",     "finance-documents")],
    "legal":       [MinIOConnector("legal",       "legal-documents")],
    "it":          [MinIOConnector("it",          "it-documents")],
    "compliance":  [MinIOConnector("compliance",  "compliance-documents")],
    "travel":      [MinIOConnector("travel",      "travel-documents")],
    "procurement": [MinIOConnector("procurement", "procurement-documents")],
    "admin":       [MinIOConnector("admin",       "admin-documents")],
    "general":     [MinIOConnector("general",     "rag-documents")],
}

# Example — uncomment and install llama-index-readers-sharepoint to enable:
# from app.connectors.sharepoint_connector import SharePointConnector
# CONNECTOR_REGISTRY["hr"].append(SharePointConnector("hr", site_id="HR_SITE_ID"))
