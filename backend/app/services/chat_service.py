import logging

from app.core.audit import QueryAudit
from app.core.config import Settings
from app.rag.llm import LLMBackend
from app.rag.vector_store import ChromaVectorStore
from app.schemas.chat import ChatQueryRequest, ChatQueryResponse, SourceReference

logger = logging.getLogger(__name__)


def build_group_filter(user_groups: list[str]) -> dict | None:
    """Return a ChromaDB where filter enforcing group-based access control.

    - Returns None when user has wildcard ('*') access — no filtering needed.
    - Otherwise builds an $or filter that passes:
        (a) public documents (allowed_groups == '*'), and
        (b) documents whose allowed_groups contains the user's group using the
            '|group|' sentinel format stored at index time.
    """
    if "*" in user_groups:
        return None

    conditions: list[dict] = [{"allowed_groups": {"$eq": "*"}}]
    for group in user_groups:
        conditions.append({"allowed_groups": {"$contains": f"|{group}|"}})

    return conditions[0] if len(conditions) == 1 else {"$or": conditions}


class ChatService:
    def __init__(self, settings: Settings, vector_store: ChromaVectorStore, llm_backend: LLMBackend) -> None:
        self.settings = settings
        self.vector_store = vector_store
        self.llm_backend = llm_backend

    def query(
        self,
        request: ChatQueryRequest,
        user_id: str = "anonymous",
        user_email: str | None = None,
        user_groups: list[str] | None = None,
        ip_address: str | None = None,
    ) -> ChatQueryResponse:
        top_k = min(request.top_k, self.settings.max_retrieval_k)
        where_filter = build_group_filter(user_groups or [])
        logger.info(
            "Query started: question=%s top_k=%s group_filter=%s",
            request.question.strip(), top_k, bool(where_filter),
        )

        audit = QueryAudit(
            user_id=user_id,
            user_email=user_email,
            user_groups=user_groups or [],
            question=request.question,
            collection=self.vector_store.collection_name,
            where_filter=where_filter,
            ip_address=ip_address,
        )

        retrieval = self.vector_store.similarity_search(
            query=request.question,
            k=top_k,
            score_threshold=request.score_threshold,
            where_filter=where_filter,
        )
        audit.record_chunks(retrieval)

        context_blocks: list[str] = []
        sources: list[SourceReference] = []
        for index, (doc, score) in enumerate(retrieval, start=1):
            source_name = doc.metadata.get("source", "unknown")
            page = doc.metadata.get("page")
            preview = doc.page_content.strip().replace("\n", " ")
            preview = preview[:280] + ("..." if len(preview) > 280 else "")
            logger.info(
                "Retrieved chunk %s: source=%s page=%s score=%.4f chunk_index=%s chunk_id=%s",
                index,
                source_name,
                page,
                float(score),
                doc.metadata.get("chunk_index"),
                doc.metadata.get("chunk_id"),
            )
            citation = f"[{source_name}]"
            context_blocks.append(f"{citation}\n{doc.page_content.strip()}")
            sources.append(
                SourceReference(
                    source=source_name,
                    score=float(score),
                    page=int(page) if isinstance(page, (int, float)) else None,
                    preview=preview,
                )
            )

        answer = self.llm_backend.answer(
            question=request.question,
            context="\n\n".join(context_blocks),
            chat_history=[message.model_dump() for message in request.chat_history],
        )
        audit.record_answer(answer, self.llm_backend.mode)
        audit.write()

        logger.info("Query completed: retrieved_chunks=%s llm_mode=%s", len(retrieval), self.llm_backend.mode)

        return ChatQueryResponse(
            answer=answer,
            sources=sources,
            retrieved_chunks=len(retrieval),
            llm_mode=self.llm_backend.mode,
        )
