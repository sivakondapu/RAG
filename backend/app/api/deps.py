from functools import lru_cache

from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi import Depends, HTTPException, status

from app.core.config import get_settings
from app.core.auth import validate_clerk_token, CurrentUser, ClerkAuthError
from app.db.session import get_db_session
from app.rag.llm import build_llm_backend
from app.rag.vector_store import ChromaVectorStore
from app.services.chat_service import ChatService
from app.services.ingestion_service import IngestionService
from app.services.object_storage import build_object_storage


# HTTP Bearer authentication scheme
security = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> CurrentUser:
    """
    Dependency to validate Clerk JWT token and extract current user.

    Raises:
        HTTPException: If token is invalid or missing
    """
    try:
        user = validate_clerk_token(credentials.credentials)
        return user
    except ClerkAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )


@lru_cache
def get_vector_store() -> ChromaVectorStore:
    settings = get_settings()
    return ChromaVectorStore(settings)


@lru_cache
def get_object_storage():
    settings = get_settings()
    return build_object_storage(settings)


@lru_cache
def get_ingestion_service() -> IngestionService:
    settings = get_settings()
    return IngestionService(
        settings=settings,
        vector_store=get_vector_store(),
        object_storage=get_object_storage(),
        repository_factory=get_db_session,
    )


@lru_cache
def get_chat_service() -> ChatService:
    settings = get_settings()
    llm_backend = build_llm_backend(settings)
    return ChatService(settings=settings, vector_store=get_vector_store(), llm_backend=llm_backend)
