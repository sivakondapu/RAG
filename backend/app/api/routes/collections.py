"""Collections endpoint — returns per-department chunk and document counts from ChromaDB + PostgreSQL."""

from __future__ import annotations

import logging
from typing import Any

import chromadb
from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.auth import CurrentUser
from app.core.config import get_settings
from app.db.session import get_db_session
from app.services.document_repository import DocumentRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/collections", tags=["collections"])

DEPARTMENTS = [
    {"id": "hr",          "collection": "hr_docs",             "name": "HR Knowledge Base",      "desc": "Policies, leave, payroll, onboarding",       "color": "from-blue-500 to-indigo-500",    "emoji": "👥"},
    {"id": "finance",     "collection": "finance_docs",        "name": "Finance & Accounting",   "desc": "Reports, budgets, expense policies",          "color": "from-emerald-500 to-teal-500",   "emoji": "💰"},
    {"id": "legal",       "collection": "legal_docs",          "name": "Legal & Compliance",     "desc": "Contracts, compliance, regulations",          "color": "from-violet-500 to-purple-500",  "emoji": "⚖️"},
    {"id": "it",          "collection": "it_docs",             "name": "IT & Security",          "desc": "Handbooks, security policies, guides",        "color": "from-amber-500 to-orange-500",   "emoji": "💻"},
    {"id": "compliance",  "collection": "compliance_docs",     "name": "Compliance",             "desc": "Regulations, audits, policies",               "color": "from-cyan-500 to-blue-500",      "emoji": "📋"},
    {"id": "travel",      "collection": "travel_docs",         "name": "Travel",                 "desc": "Travel policies, booking, expenses",          "color": "from-sky-500 to-cyan-500",       "emoji": "✈️"},
    {"id": "procurement", "collection": "procurement_docs",    "name": "Procurement",            "desc": "Vendor contracts, SOWs, RFPs",                "color": "from-rose-500 to-pink-500",      "emoji": "📦"},
    {"id": "admin",       "collection": "admin_docs",          "name": "Admin",                  "desc": "Administrative policies and guidelines",      "color": "from-gray-500 to-slate-500",     "emoji": "🏢"},
    {"id": "general",     "collection": "enterprise_rag_docs", "name": "General / Enterprise",   "desc": "General enterprise knowledge base",           "color": "from-indigo-500 to-violet-500",  "emoji": "🏛️"},
]


def _chroma_client(settings) -> chromadb.ClientAPI:
    if settings.chroma_host:
        logger.debug(
            "[collections] Connecting to remote ChromaDB host=%s port=%s",
            settings.chroma_host, settings.chroma_port,
        )
        return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
    logger.debug("[collections] Using local ChromaDB persistence path=%s", settings.chroma_dir)
    return chromadb.PersistentClient(path=str(settings.chroma_dir))


@router.get("")
def list_collections(
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    settings = get_settings()
    logger.info("[collections] Fetching stats for all departments")

    # ── PostgreSQL: indexed document counts per department ──────────────────
    dept_doc_counts: dict[str, int] = {}
    dept_chunk_counts_db: dict[str, int] = {}
    try:
        with get_db_session() as session:
            repo = DocumentRepository(session)
            all_docs = repo.list_documents()
        for doc in all_docs:
            if doc.status == "indexed":
                dept = doc.department or "general"
                dept_doc_counts[dept] = dept_doc_counts.get(dept, 0) + 1
                dept_chunk_counts_db[dept] = dept_chunk_counts_db.get(dept, 0) + (doc.chunked_documents or 0)
        logger.info("[collections] DB doc counts: %s", dept_doc_counts)
    except Exception:
        logger.exception("[collections] Failed to fetch document counts from PostgreSQL")

    # ── ChromaDB: chunk counts per collection ───────────────────────────────
    chroma_counts: dict[str, int] = {}
    try:
        client = _chroma_client(settings)
        existing_names = {c.name for c in client.list_collections()}
        logger.info("[collections] ChromaDB collections present: %s", sorted(existing_names))
        for dept in DEPARTMENTS:
            col_name = dept["collection"]
            if col_name in existing_names:
                col = client.get_collection(col_name)
                count = col.count()
                chroma_counts[col_name] = count
                logger.debug("[collections] %s → %s chunks", col_name, count)
            else:
                chroma_counts[col_name] = 0
                logger.debug("[collections] %s → not in ChromaDB yet", col_name)
    except Exception:
        logger.exception("[collections] Failed to fetch chunk counts from ChromaDB")

    results = [
        {
            "id": dept["id"],
            "collection_name": dept["collection"],
            "name": dept["name"],
            "desc": dept["desc"],
            "color": dept["color"],
            "emoji": dept["emoji"],
            "chunks": chroma_counts.get(dept["collection"], 0),
            "docs": dept_doc_counts.get(dept["id"], 0),
        }
        for dept in DEPARTMENTS
    ]

    logger.info(
        "[collections] Response: %s departments | total_chunks=%s | total_docs=%s",
        len(results),
        sum(r["chunks"] for r in results),
        sum(r["docs"] for r in results),
    )
    return {"collections": results}
