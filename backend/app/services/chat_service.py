"""Chat service — orchestrates the complete query-answer pipeline.

Supports two execution modes selected by the PIPELINE_MODE environment variable:

  legacy (default): Linear pipeline — vector search → LLM answer.
    Fast, simple, no guardrails or quality gates.  Use for development
    or when langgraph/openai packages are not installed.

  langgraph: Full LangGraph pipeline — pre-guardrail → query analysis →
    SME routing → retrieval → grading → answer → judge → post-guardrail.
    Adds ~2-4 extra LLM calls per query but dramatically improves answer
    quality, safety, and traceability.

The mode is read once at service construction time and stays fixed for the
lifetime of the process.
"""

import logging
import os

from app.core.audit import QueryAudit
from app.core.config import Settings
from app.rag.llm import LLMBackend
from app.rag.vector_store import ChromaVectorStore
from app.schemas.chat import ChatQueryRequest, ChatQueryResponse, SourceReference

logger = logging.getLogger(__name__)

# Read pipeline mode from environment variable.
# Set PIPELINE_MODE=langgraph in .env to enable the full pipeline.
_PIPELINE_MODE = os.environ.get("PIPELINE_MODE", "legacy").lower()


# Department → ChromaDB collection mapping (mirrors the router node).
_GROUP_TO_COLLECTION: dict[str, str] = {
    "hr": "hr_docs",
    "finance": "finance_docs",
    "legal": "legal_docs",
    "it": "it_docs",
    "operations": "operations_docs",
    "sales": "sales_docs",
    "procurement": "procurement_docs",
    "compliance": "compliance_docs",
}


def build_group_filter(user_groups: list[str]) -> dict | None:
    """Build an audit-log-only description of the ACL filter being applied.

    NOTE: This filter is stored in the audit log for observability but is NOT
    passed to ChromaDB for querying.  ChromaDB 1.5.9 does not reliably support
    $contains inside $or expressions.  Access control is enforced in Python
    after retrieval via _user_has_access().

    Returns None for wildcard users (all-access), otherwise a dict describing
    the intended group filter (for audit/debugging only).
    """
    if "*" in user_groups:
        return None

    conditions: list[dict] = [{"allowed_groups": {"$eq": "*"}}]
    for group in user_groups:
        conditions.append({"allowed_groups": {"$contains": f"|{group}|"}})

    return conditions[0] if len(conditions) == 1 else {"$or": conditions}


def _user_has_access(doc, user_groups: list[str]) -> bool:
    """Return True if the user may read this document chunk.

    Checks the pipe-wrapped 'allowed_groups' metadata field:
      '*'            → public, everyone may read
      '|hr|'         → HR members only
      '|hr|finance|' → HR or Finance members

    Used instead of a ChromaDB where_filter because $contains inside $or
    is unreliable across ChromaDB patch versions.
    """
    if "*" in user_groups:
        return True
    groups_value = doc.metadata.get("allowed_groups", "*")
    if groups_value == "*":
        return True
    for group in user_groups:
        if f"|{group}|" in groups_value:
            return True
    return False


class ChatService:
    """Orchestrates the complete query-answer flow for a single user question.

    Dispatches to either the legacy linear pipeline or the LangGraph pipeline
    based on the PIPELINE_MODE environment variable.

    The legacy pipeline is:
      vector search → LLM answer → audit write

    The LangGraph pipeline is:
      pre_guardrail → query_analysis → sme_router → retrieve → grade
        → answer → judge → post_guardrail → audit write
    """

    def __init__(
        self,
        settings: Settings,
        vector_store: ChromaVectorStore,
        llm_backend: LLMBackend,
        vector_stores: dict[str, ChromaVectorStore] | None = None,
        routing_store: ChromaVectorStore | None = None,
    ) -> None:
        """Wire up the dependencies needed for query processing.

        Args:
            settings: Global app config (retrieval limits, etc.).
            vector_store: Default ChromaDB collection (used in legacy mode).
            llm_backend: The LLM used in legacy mode for answer generation.
            vector_stores: Dict of {collection_name: store} for LangGraph mode.
                If None, a single-entry dict using vector_store is built automatically.
            routing_store: Optional ChromaVectorStore for the SME routing_index
                collection. Pass None to skip Tier 1 routing.
        """
        self.settings = settings
        self.vector_store = vector_store
        self.llm_backend = llm_backend
        self.routing_store = routing_store

        # Build the collection map for the LangGraph pipeline.
        # The default store is registered under both 'enterprise_rag_docs' and
        # 'general' so routing always has a fallback.
        if vector_stores:
            self.vector_stores = vector_stores
        else:
            self.vector_stores = {
                vector_store.collection_name: vector_store,
                "enterprise_rag_docs": vector_store,
            }

        # Initialise ModelSelector if running in LangGraph mode
        self._model_selector = None
        if _PIPELINE_MODE == "langgraph":
            try:
                from app.rag.pipeline.model_selector import ModelSelector
                self._model_selector = ModelSelector(settings)
                logger.info("[chat_service] LangGraph pipeline mode active, provider=%s", self._model_selector.provider)
            except Exception as exc:
                logger.warning("[chat_service] Failed to init ModelSelector, falling back to legacy: %s", exc)

    def query(
        self,
        request: ChatQueryRequest,
        user_id: str = "anonymous",
        user_email: str | None = None,
        user_groups: list[str] | None = None,
        ip_address: str | None = None,
    ) -> ChatQueryResponse:
        """Handle a single user query end-to-end.

        Dispatches to the appropriate pipeline based on PIPELINE_MODE.
        Both pipelines write to the same dual-sink audit log (PostgreSQL + JSON).

        Args:
            request: Parsed request body with question, top_k, score_threshold,
                and optional chat_history.
            user_id: Clerk user ID — stored in the audit log.
            user_email: Optional email for audit log readability.
            user_groups: Group memberships used to filter documents.
            ip_address: Client IP for audit log forensics.

        Returns:
            ChatQueryResponse with answer, source citations, and metadata.
        """
        if _PIPELINE_MODE == "langgraph" and self._model_selector is not None:
            return self._query_langgraph(request, user_id, user_email, user_groups, ip_address)
        return self._query_legacy(request, user_id, user_email, user_groups, ip_address)

    # ─── LangGraph pipeline ────────────────────────────────────────────────────

    def _query_langgraph(
        self,
        request: ChatQueryRequest,
        user_id: str,
        user_email: str | None,
        user_groups: list[str] | None,
        ip_address: str | None,
    ) -> ChatQueryResponse:
        """Execute the full LangGraph RAG pipeline for a query.

        Builds and runs the LangGraph graph with the initial state derived from
        the request.  After the graph finishes, extracts the final answer and
        source references from the graph state.

        The pipeline trace is automatically written to the audit JSON file by
        the PipelineStage context managers inside each node.
        """
        from app.rag.pipeline.graph import build_rag_graph

        top_k = min(request.top_k, self.settings.max_retrieval_k)
        where_filter = build_group_filter(user_groups or [])
        collection = self.vector_store.collection_name

        # Initialise the per-query audit accumulator
        audit = QueryAudit(
            user_id=user_id,
            user_email=user_email,
            user_groups=user_groups or [],
            question=request.question,
            collection=collection,
            where_filter=where_filter,
            ip_address=ip_address,
        )

        # Build the graph — nodes receive audit via partial injection in graph.py
        graph = build_rag_graph(
            model_selector=self._model_selector,
            vector_stores=self.vector_stores,
            routing_store=self.routing_store,
            audit=audit,
        )

        # Initial state — every field marked total=False starts as 'not yet set'
        initial_state = {
            "question": request.question,
            "user_id": user_id,
            "user_email": user_email,
            "user_groups": user_groups or [],
            "ip_address": ip_address,
            "collection": collection,
            "where_filter": where_filter,
            "chat_history": [m.model_dump() for m in request.chat_history],
            "top_k": top_k,
            "score_threshold": request.score_threshold,
            "retries": 0,
            "judge_retries": 0,
            "best_answer": "",
            "best_score": 0.0,
            "candidate_index": 0,
        }

        try:
            final_state = graph.invoke(initial_state)
        except Exception as exc:
            logger.exception("[chat_service] LangGraph pipeline crashed: %s", exc)
            # Fall back to legacy pipeline on graph crash
            return self._query_legacy(
                request, user_id, user_email, user_groups, ip_address
            )

        # If blocked by pre-guardrail, return the block reason as the answer
        if not final_state.get("guardrail_passed", True):
            block_reason = final_state.get("guardrail_block_reason", "Query blocked by safety filter.")
            audit.record_answer(block_reason, "guardrail")
            audit.write()
            return ChatQueryResponse(
                answer=block_reason,
                sources=[],
                retrieved_chunks=0,
                llm_mode="guardrail",
            )

        # If blocked by post-guardrail, return the block reason
        if not final_state.get("post_guardrail_passed", True):
            block_reason = final_state.get("post_guardrail_block_reason", "Response blocked for safety.")
            audit.record_answer(block_reason, "post_guardrail")
            audit.write()
            return ChatQueryResponse(
                answer=block_reason,
                sources=[],
                retrieved_chunks=0,
                llm_mode="post_guardrail",
            )

        # Extract final answer (post-guardrail may have redacted PII)
        final_answer = final_state.get("final_answer") or final_state.get("answer", "")

        # Build source references from the chunks that were used
        chunks = final_state.get("chunks", [])
        sources: list[SourceReference] = []
        for doc, score in chunks:
            source_name = doc.metadata.get("source", "unknown")
            page = doc.metadata.get("page")
            preview = doc.page_content.strip().replace("\n", " ")
            preview = preview[:280] + ("..." if len(preview) > 280 else "")
            sources.append(SourceReference(
                source=source_name,
                score=float(score),
                page=int(page) if isinstance(page, (int, float)) else None,
                preview=preview,
            ))

        llm_mode = f"langgraph:{final_state.get('llm_model', 'unknown')}"
        audit.record_chunks(chunks)
        audit.record_answer(final_answer, llm_mode)
        audit.write()

        logger.info(
            "[chat_service] LangGraph query complete: chunks=%s mode=%s judge_retries=%s",
            len(chunks), llm_mode, final_state.get("judge_retries", 0),
        )

        return ChatQueryResponse(
            answer=final_answer,
            sources=sources,
            retrieved_chunks=len(chunks),
            llm_mode=llm_mode,
        )

    # ─── Legacy pipeline ───────────────────────────────────────────────────────

    def _pick_store_for_groups(self, user_groups: list[str]):
        """Return the most appropriate vector store for the user's group memberships.

        Checks each of the user's groups against _GROUP_TO_COLLECTION and returns
        the first matching department store.  Falls back to the default store
        (enterprise_rag_docs) if no department-specific collection is found.

        This gives the legacy pipeline basic routing without requiring LangGraph.
        """
        for group in user_groups:
            collection = _GROUP_TO_COLLECTION.get(group)
            if collection and collection in self.vector_stores:
                dept_store = self.vector_stores[collection]
                if dept_store.count() > 0:
                    logger.info("[legacy] Routing to department collection=%s for group=%s", collection, group)
                    return dept_store
        return self.vector_store  # default: enterprise_rag_docs

    def _query_legacy(
        self,
        request: ChatQueryRequest,
        user_id: str,
        user_email: str | None,
        user_groups: list[str] | None,
        ip_address: str | None,
    ) -> ChatQueryResponse:
        """Execute the original linear pipeline (no guardrails, no judge).

        Steps:
          1. Pick the best department collection for the user's groups.
          2. Retrieve candidate chunks (no ChromaDB ACL filter — Python-side below).
          3. Filter chunks with _user_has_access() to enforce group access control.
          4. Build citation-prefixed context for the LLM.
          5. Ask the LLM to generate an answer.
          6. Write dual-sink audit record.
        """
        groups = user_groups or []
        top_k = min(request.top_k, self.settings.max_retrieval_k)
        # Build filter for audit log only — NOT passed to ChromaDB (see build_group_filter).
        where_filter = build_group_filter(groups)

        # Pick the right collection (hr_docs for HR users, finance_docs for Finance, etc.)
        store = self._pick_store_for_groups(groups)

        logger.info(
            "[legacy] Query: question=%s top_k=%s collection=%s",
            request.question.strip(), top_k, store.collection_name,
        )

        audit = QueryAudit(
            user_id=user_id,
            user_email=user_email,
            user_groups=groups,
            question=request.question,
            collection=store.collection_name,
            where_filter=where_filter,
            ip_address=ip_address,
        )

        # Retrieve extra candidates then filter in Python — avoids ChromaDB $contains bug.
        raw_retrieval = store.similarity_search(
            query=request.question,
            k=top_k * 2,
            score_threshold=request.score_threshold,
            where_filter=None,  # ACL enforced below
        )
        retrieval = [(doc, score) for doc, score in raw_retrieval if _user_has_access(doc, groups)]
        retrieval = retrieval[:top_k]
        audit.record_chunks(retrieval)

        # Build citation-prefixed context blocks for the LLM prompt
        context_blocks: list[str] = []
        sources: list[SourceReference] = []
        for index, (doc, score) in enumerate(retrieval, start=1):
            source_name = doc.metadata.get("source", "unknown")
            page = doc.metadata.get("page")
            preview = doc.page_content.strip().replace("\n", " ")
            preview = preview[:280] + ("..." if len(preview) > 280 else "")
            logger.info(
                "[legacy] Chunk %s: source=%s page=%s score=%.4f",
                index, source_name, page, float(score),
            )
            context_blocks.append(f"[{source_name}]\n{doc.page_content.strip()}")
            sources.append(SourceReference(
                source=source_name,
                score=float(score),
                page=int(page) if isinstance(page, (int, float)) else None,
                preview=preview,
            ))

        # Generate answer
        answer = self.llm_backend.answer(
            question=request.question,
            context="\n\n".join(context_blocks),
            chat_history=[m.model_dump() for m in request.chat_history],
        )
        audit.record_answer(answer, self.llm_backend.mode)
        audit.write()

        logger.info("[legacy] Query complete: chunks=%s mode=%s", len(retrieval), self.llm_backend.mode)

        return ChatQueryResponse(
            answer=answer,
            sources=sources,
            retrieved_chunks=len(retrieval),
            llm_mode=self.llm_backend.mode,
        )
