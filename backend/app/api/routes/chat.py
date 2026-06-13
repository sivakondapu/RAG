from fastapi import APIRouter, Depends, Request

from app.api.deps import get_chat_service, get_current_user
from app.core.auth import CurrentUser
from app.schemas.chat import ChatQueryRequest, ChatQueryResponse
from app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/query", response_model=ChatQueryResponse)
def query_documents(
    payload: ChatQueryRequest,
    request: Request,
    chat_service: ChatService = Depends(get_chat_service),
    current_user: CurrentUser = Depends(get_current_user),
) -> ChatQueryResponse:
    ip = request.headers.get("X-Forwarded-For") or (
        request.client.host if request.client else None
    )
    return chat_service.query(
        payload,
        user_id=current_user.user_id,
        user_email=current_user.email,
        user_groups=current_user.groups,
        ip_address=ip,
    )
