"""FastAPI dependency injection — all shared service singletons live here.

Dependencies are created once (lru_cache) and reused across all requests.
This avoids reconnecting to ChromaDB, PostgreSQL, and MinIO on every call.

Dependency tree:
  get_vector_store()        → ChromaVectorStore (default collection)
  get_vector_stores()       → dict of all department collections
  get_object_storage()      → ObjectStorageService (MinIO or local)
  get_ingestion_service()   → IngestionService
  get_chat_service()        → ChatService (uses both stores + LLM backend)
  get_current_user()        → CurrentUser (from Clerk JWT validation)
"""

from functools import lru_cache

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.auth import ClerkAuthError, CurrentUser, validate_clerk_token
from app.core.config import get_settings
from app.db.session import get_db_session
from app.rag.llm import build_llm_backend
from app.rag.vector_store import ChromaVectorStore
from app.services.chat_service import ChatService
from app.services.ingestion_service import IngestionService
from app.services.object_storage import build_object_storage

# HTTP Bearer authentication scheme — extracts the JWT from 'Authorization: Bearer ...'
security = HTTPBearer()

# Department-to-collection mapping — mirrors the router node's mapping.
# Each department gets its own ChromaDB collection so documents are isolated.
_DEPT_COLLECTIONS = {
    "hr": "hr_docs",
    "finance": "finance_docs",
    "legal": "legal_docs",
    "it": "it_docs",
    "operations": "operations_docs",
    "sales": "sales_docs",
    "procurement": "procurement_docs",
    "compliance": "compliance_docs",
    "general": "enterprise_rag_docs",
}


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> CurrentUser:
    """Validate the Clerk JWT token and return the authenticated user.

    Called on every protected endpoint.  Raises 401 if the token is missing,
    expired, or has an invalid signature.

    Returns:
        CurrentUser with user_id, email, and group memberships.

    Raises:
        HTTPException 401 if authentication fails.
    """
    try:
        return validate_clerk_token(credentials.credentials)
    except ClerkAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        )


@lru_cache
def get_vector_store() -> ChromaVectorStore:
    """Return the default ChromaDB vector store (enterprise_rag_docs collection).

    Used by the legacy pipeline and as the fallback collection in the
    LangGraph pipeline when routing can't find a department-specific collection.
    """
    settings = get_settings()
    return ChromaVectorStore(settings)


@lru_cache
def get_vector_stores() -> dict[str, ChromaVectorStore]:
    """Return all department-specific ChromaDB collections as a dict.

    The LangGraph pipeline uses this dict to search the right collection
    after the router determines the department.  Collections are created
    lazily on first access (ChromaDB get_or_create semantics).

    Returns:
        Dict mapping collection_name → ChromaVectorStore instance.
    """
    settings = get_settings()
    stores: dict[str, ChromaVectorStore] = {}
    for _dept, collection_name in _DEPT_COLLECTIONS.items():
        stores[collection_name] = ChromaVectorStore(settings, collection_name=collection_name)
    # Also register the default store under its actual name for convenience
    default_store = get_vector_store()
    stores[default_store.collection_name] = default_store
    return stores


@lru_cache
def get_routing_store() -> ChromaVectorStore | None:
    """Return the SME routing_index ChromaDB collection (Tier 1 router).

    Returns None if the routing_index collection doesn't exist yet — the
    graph handles this gracefully by skipping to LLM routing.
    """
    settings = get_settings()
    try:
        store = ChromaVectorStore(settings, collection_name="routing_index")
        # Check if the collection has any documents — if empty, return None
        # so the pipeline skips Tier 1 without wasting a search call.
        if store.count() == 0:
            return None
        return store
    except Exception:
        return None


@lru_cache
def get_object_storage():
    """Return the configured object storage backend (MinIO or local filesystem)."""
    settings = get_settings()
    return build_object_storage(settings)


@lru_cache
def get_ingestion_service() -> IngestionService:
    """Return the ingestion service that handles file upload, parsing, and indexing."""
    settings = get_settings()
    return IngestionService(
        settings=settings,
        vector_store=get_vector_store(),
        object_storage=get_object_storage(),
        repository_factory=get_db_session,
    )


@lru_cache
def get_chat_service() -> ChatService:
    """Return the chat service configured for the active pipeline mode.

    In legacy mode: wraps the simple linear pipeline (vector search + LLM).
    In langgraph mode: provides all department stores and the routing store
      to the ChatService so it can dispatch to the LangGraph pipeline.

    PIPELINE_MODE is read from the environment variable of the same name.
    """
    settings = get_settings()
    llm_backend = build_llm_backend(settings)
    return ChatService(
        settings=settings,
        vector_store=get_vector_store(),
        llm_backend=llm_backend,
        vector_stores=get_vector_stores(),
        routing_store=get_routing_store(),
    )
