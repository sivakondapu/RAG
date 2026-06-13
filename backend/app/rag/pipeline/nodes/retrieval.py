"""Retrieval and chunk grading nodes.

retrieve_node: Searches ChromaDB for the most similar chunks to the user's
  query (or sub-queries) in the department collection chosen by the router.

grade_node: Asks the LLM to evaluate whether the retrieved chunks are actually
  relevant to the question.  This is the first quality gate — if chunks are
  off-topic, we don't waste the answer node's context window on them.

Two-node design rationale:
  Vector similarity ≠ relevance.  A chunk about 'employee performance reviews'
  might score high similarity to 'what is the leave policy?' because both
  contain HR vocabulary.  The grade node catches these false positives and
  either discards them or triggers a new retrieval cycle.

ACL strategy:
  Access control is enforced in Python after retrieval, not via ChromaDB
  where_filter.  This is intentional: ChromaDB 1.x has inconsistent support
  for $contains inside $or expressions across patch releases, and Python-side
  filtering is 100% reliable for the pipe-wrapped group format (|hr|finance|).
"""

from __future__ import annotations

import logging

from langchain_core.documents import Document

from app.core.audit import QueryAudit
from app.rag.pipeline.llm_caller import LLMCallError, parse_llm
from app.rag.pipeline.model_selector import ModelSelector
from app.rag.pipeline.schemas import GradeResult
from app.rag.pipeline.state import RAGGraphState

logger = logging.getLogger(__name__)

# Minimum fraction of chunks that must pass grading before we consider the
# retrieval successful.  If fewer than this fraction are relevant, trigger
# a corrective action.
MIN_RELEVANT_FRACTION = 0.4

# Minimum absolute number of relevant chunks required to proceed.
MIN_RELEVANT_CHUNKS = 1


def _user_has_access(doc: "Document", user_groups: list[str]) -> bool:
    """Check whether the current user can read a document chunk.

    Documents store access rules in 'allowed_groups' metadata:
      '*'            — public, all users may read
      '|hr|'         — only HR group members
      '|hr|finance|' — HR or Finance members (pipe-separated list)

    The pipe-wrap prevents substring false matches: '|hr|' does NOT match
    inside '|procurement|' even though both contain 'r'.

    Args:
        doc: A LangChain Document with 'allowed_groups' in metadata.
        user_groups: The authenticated user's group memberships.

    Returns:
        True if the user may read this chunk, False otherwise.
    """
    if "*" in user_groups:
        return True  # wildcard user (e.g. admin) sees everything

    groups_value = doc.metadata.get("allowed_groups", "*")

    if groups_value == "*":
        return True  # public document

    for group in user_groups:
        if f"|{group}|" in groups_value:
            return True

    return False


def retrieve_node(
    state: RAGGraphState,
    *,
    vector_stores: dict,  # dict[collection_name: str, ChromaVectorStore]
    audit: QueryAudit,
) -> dict:
    """Fetch the most similar chunks from the appropriate department collection.

    Uses the sub_queries from query_analysis (one or more search queries) and
    the collection selected by the router.  If a query is compound, runs all
    sub-queries and merges results, deduplicating by chunk_id.

    ACL is enforced in Python after retrieval (see _user_has_access) rather
    than via ChromaDB where_filter, which has inconsistent support for
    $contains inside $or across ChromaDB patch releases.

    Reads:
      state['sub_queries']        — search queries (list, usually 1 item)
      state['routing_candidates'] — to determine which collection to search
      state['candidate_index']    — which candidate to use right now
      state['user_groups']        — used for Python-side ACL filtering
      state['top_k']              — max results per query
      state['score_threshold']    — minimum similarity score

    Sets:
      state['chunks'] — list of (Document, float) tuples that passed ACL + dedup
    """
    sub_queries = state.get("sub_queries", [state.get("active_question", "")])
    candidates = state.get("routing_candidates", [("general", None, 0.0)])
    idx = state.get("candidate_index", 0)
    user_groups: list[str] = state.get("user_groups", [])
    top_k = state.get("top_k", 6)
    score_threshold = state.get("score_threshold")
    retries = state.get("retries", 0)

    # Pick the current candidate department and its collection
    if idx < len(candidates):
        dept, subdept, _ = candidates[idx]
    else:
        dept, subdept = "general", None

    # Map department to collection name
    from app.rag.pipeline.nodes.router import _dept_to_collection
    collection_name = _dept_to_collection(dept)

    # Get the right vector store — fall back to the first available store
    store = vector_stores.get(collection_name) or next(iter(vector_stores.values()), None)
    if store is None:
        logger.error("[retrieval] No vector store available")
        return {"chunks": [], "retries": retries + 1}

    with audit.stage("retrieval", attempt=retries + 1, department=dept, sub_queries=sub_queries) as stage:
        all_chunks: list[tuple[Document, float]] = []
        seen_ids: set[str] = set()

        for sub_query in sub_queries:
            try:
                # Retrieve extra candidates (top_k*2) because ACL filtering reduces the set.
                # No ChromaDB where_filter — access control applied in Python below.
                results = store.similarity_search(
                    query=sub_query,
                    k=top_k * 2,
                    score_threshold=score_threshold,
                    where_filter=None,
                )
            except Exception as exc:
                logger.warning("[retrieval] Search failed for query '%s': %s", sub_query[:80], exc)
                continue

            for doc, score in results:
                chunk_id = doc.metadata.get("chunk_id", "")
                if chunk_id and chunk_id in seen_ids:
                    continue  # deduplicate across sub-queries
                seen_ids.add(chunk_id)
                # Python-side ACL check — replaces ChromaDB $contains/$or filter
                if _user_has_access(doc, user_groups):
                    all_chunks.append((doc, score))

        # Sort merged results by score descending and cap at top_k
        all_chunks.sort(key=lambda x: x[1], reverse=True)
        all_chunks = all_chunks[:top_k]

        stage.set(
            chunks_found=len(all_chunks),
            collection=collection_name,
            score_threshold=score_threshold,
        )

        logger.info(
            "[retrieval] attempt=%s dept=%s collection=%s found=%s",
            retries + 1, dept, collection_name, len(all_chunks),
        )

        return {"chunks": all_chunks, "retries": retries + 1}


def grade_node(
    state: RAGGraphState,
    *,
    model_selector: ModelSelector,
    audit: QueryAudit,
) -> dict:
    """Grade the retrieved chunks for relevance to the question.

    Asks the LLM to evaluate each chunk individually.  Chunks that the LLM
    considers irrelevant are filtered out before the answer node sees them.

    If fewer than MIN_RELEVANT_FRACTION of chunks pass grading, sets
    grade=False and recommends a corrective strategy:
      - No chunks at all → 'change_department' (wrong collection)
      - Some chunks but low quality → 'retrieve_more' (need more context)
      - Score threshold too strict → 'retrieve_more'

    Sets:
      state['chunks']              — filtered to only the relevant chunks
      state['grade']               — True if enough relevant chunks were found
      state['grade_reason']        — explanation of the grading decision
      state['corrective_strategy'] — what to do if grade=False
    """
    chunks = state.get("chunks", [])
    active_question = state.get("active_question", state.get("question", ""))
    retries = state.get("retries", 0)

    with audit.stage("grade", attempt=retries, department=state.get("routing_candidates", [("general",)])[0][0]) as stage:
        if not chunks:
            # Nothing retrieved — definitely wrong collection or no matching docs
            stage.set(relevant=False, relevant_count=0, total_count=0, strategy="change_department")
            return {
                "grade": False,
                "grade_reason": "No chunks retrieved — likely wrong department or no matching documents.",
                "corrective_strategy": "change_department",
            }

        if model_selector.api_key is None:
            # No LLM — pass all chunks through without grading
            logger.warning("[grade] No LLM available, skipping chunk grading")
            stage.set(relevant=True, relevant_count=len(chunks), total_count=len(chunks), method="no_llm_passthrough")
            return {
                "chunks": chunks,
                "grade": True,
                "grade_reason": "Grading skipped (no LLM configured) — all retrieved chunks passed.",
                "corrective_strategy": None,
            }

        relevant_chunks: list[tuple[Document, float]] = []
        grade_details: list[dict] = []

        for doc, score in chunks:
            chunk_preview = doc.page_content.strip()[:600]  # limit token usage per chunk
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a document relevance grader. "
                        "Your job is to determine whether a retrieved document chunk "
                        "contains information useful for answering the user's question."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"QUESTION: {active_question}\n\n"
                        f"DOCUMENT CHUNK:\n{chunk_preview}\n\n"
                        "Is this chunk relevant to the question? "
                        "Be strict — only mark relevant if the chunk directly helps answer the question."
                    ),
                },
            ]

            try:
                result: GradeResult = parse_llm(
                    model=model_selector.classifier_model(),
                    messages=messages,
                    schema=GradeResult,
                    api_key=model_selector.api_key,
                    provider=model_selector.provider,
                )
                if result.relevant:
                    relevant_chunks.append((doc, score))
                grade_details.append({
                    "source": doc.metadata.get("source", "?"),
                    "relevant": result.relevant,
                    "confidence": result.confidence,
                    "reason": result.reason,
                })
            except LLMCallError as exc:
                # If grading fails for a chunk, include it (fail-open)
                logger.warning("[grade] Chunk grading failed, including chunk: %s", exc)
                relevant_chunks.append((doc, score))

        relevant_count = len(relevant_chunks)
        total_count = len(chunks)
        fraction = relevant_count / total_count if total_count > 0 else 0.0

        # Decide if the retrieval was good enough
        grade_passed = (
            relevant_count >= MIN_RELEVANT_CHUNKS
            and fraction >= MIN_RELEVANT_FRACTION
        )

        # Choose corrective strategy based on what went wrong
        if not grade_passed:
            if relevant_count == 0:
                strategy = "change_department"
                reason = f"0/{total_count} chunks were relevant — likely wrong department."
            else:
                strategy = "retrieve_more"
                reason = f"Only {relevant_count}/{total_count} chunks relevant ({fraction:.0%}). Need more context."
        else:
            strategy = None
            reason = f"{relevant_count}/{total_count} chunks are relevant ({fraction:.0%})."

        stage.set(
            relevant=grade_passed,
            relevant_count=relevant_count,
            total_count=total_count,
            fraction=round(fraction, 2),
            strategy=strategy,
            details=grade_details,
        )

        logger.info(
            "[grade] relevant=%s (%s/%s) strategy=%s",
            grade_passed, relevant_count, total_count, strategy,
        )

        return {
            "chunks": relevant_chunks if grade_passed else chunks,  # keep all if none are relevant so answer still has context
            "grade": grade_passed,
            "grade_reason": reason,
            "corrective_strategy": strategy,
        }
