"""
Dual-sink audit logger for RAG queries.

Every query is recorded in two places:
  1. PostgreSQL  query_audit_log  — permanent, queryable, compliance-grade
  2. responses/  JSON files       — human-readable debug snapshots

PostgreSQL record contains the essentials: who, what, when, IP, which docs,
permission outcome, LLM mode, and response length.

JSON file adds the full retrieved text, exact ChromaDB filter, and a
pipeline_trace array so you can replay and debug any query step-by-step.

pipeline_trace format
─────────────────────
Each entry in pipeline_trace represents one node/stage that ran during the
query. Entries are appended in execution order. Each entry always has:

  stage       string   node name
  duration_ms float    wall time for that node in milliseconds

Plus stage-specific fields, e.g.:

  pre_guardrail:
    result        "pass" | "block"
    category      "safe" | "prompt_injection" | "off_topic" | "pii_in_query" | "harmful_intent"
    pii_redacted  bool   (true if query was sanitised before processing)

  pre_rewrite:
    triggered         bool
    original_question string
    rewritten_question string | null
    reason            string

  query_analysis:
    is_compound  bool
    sub_queries  list[string]
    complexity   "simple" | "moderate" | "complex"
    llm_model    string
    judge_model  string

  sme_routing:
    candidates  list[{department, subdepartment, confidence}]
    top_dept    string

  retrieval:
    attempt       int
    department    string
    sub_queries   list[string]
    chunks_found  int

  grade:
    attempt    int
    department string
    relevant   bool
    confidence float
    reason     string
    model      string

  corrective_rewrite:
    attempt            int
    original_question  string
    rewritten_question string
    strategy           string
    same_department    bool

  llm_fallback:
    attempt            int
    tried_departments  list[string]
    suggested          list[string]
    confidence         float

  answer:
    model      string
    context_chunks int

  judge:
    attempt    int
    scores     {faithfulness, relevance, completeness, overall}
    passed     bool
    failure_reason  string | null
    suggested_action string | null
    model      string

  post_guardrail:
    action             "pass" | "redact_and_pass" | "block"
    pii_detected       bool
    confidentiality_violation bool
    ungrounded_claim   bool
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Any

logger = logging.getLogger(__name__)

_AUDIT_DIR: Path | None = None


def configure_audit_dir(path: Path) -> None:
    global _AUDIT_DIR
    path.mkdir(parents=True, exist_ok=True)
    _AUDIT_DIR = path
    logger.info("Audit log directory: %s", path.resolve())


class PipelineStage:
    """
    Context manager that times one pipeline stage and appends its data to
    the parent QueryAudit trace on exit.

    Usage:
        with audit.stage("sme_routing") as s:
            candidates = query_routing_index(question)
            s.set(
                candidates=[{"department": d, "subdepartment": sub, "confidence": c}
                            for d, sub, c in candidates],
                top_dept=candidates[0][0] if candidates else None,
            )
        # stage entry is appended to audit._trace automatically on exit
    """

    def __init__(self, audit: "QueryAudit", name: str, **initial_kwargs: Any) -> None:
        self._audit = audit
        self._data: dict[str, Any] = {"stage": name, **initial_kwargs}
        self._start = time.monotonic()

    def __enter__(self) -> "PipelineStage":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self._data["duration_ms"] = round((time.monotonic() - self._start) * 1000, 1)
        if exc_type is not None:
            self._data["error"] = str(exc_val)
        self._audit._trace.append(self._data)

    def set(self, **kwargs: Any) -> "PipelineStage":
        """Add or update fields on this stage record."""
        self._data.update(kwargs)
        return self


class QueryAudit:
    """
    Collects data during a single chat query, then writes to both sinks.

    Basic usage (current linear pipeline):
        audit = QueryAudit(user_id=..., ...)
        with audit.stage("retrieval") as s:
            result = vector_store.similarity_search(...)
            s.set(chunks_found=len(result))
        audit.record_chunks(result)
        with audit.stage("answer") as s:
            answer = llm.answer(...)
            s.set(model=llm.mode)
        audit.record_answer(answer, llm.mode)
        audit.write()

    LangGraph pipeline — each node calls audit.stage():
        async def grade_node(state, audit):
            with audit.stage("grade", attempt=state["retries"] + 1) as s:
                out = await llm.parse(GradeResult, ...)
                s.set(relevant=out.relevant, confidence=out.confidence,
                      reason=out.reason, model=state["llm_model"])
            return {"grade": out.relevant, "grade_reason": out.reason}
    """

    def __init__(
        self,
        *,
        user_id: str,
        user_email: str | None,
        user_groups: list[str],
        question: str,
        collection: str,
        where_filter: dict | None,
        ip_address: str | None = None,
    ) -> None:
        self.user_id = user_id
        self.user_email = user_email
        self.user_groups = user_groups
        self.question = question
        self.collection = collection
        self.where_filter = where_filter
        self.ip_address = ip_address

        self.chunks: list[dict] = []
        self.answer: str = ""
        self.llm_mode: str = "unknown"
        self._start = time.monotonic()
        self._trace: list[dict] = []

    # ── stage recording ───────────────────────────────────────────────────────

    def stage(self, name: str, **initial_kwargs: Any) -> PipelineStage:
        """Return a PipelineStage context manager for the named pipeline node."""
        return PipelineStage(self, name, **initial_kwargs)

    def record_stage(self, data: dict) -> None:
        """Directly append a pre-built stage dict (for LangGraph nodes that manage timing themselves)."""
        self._trace.append(data)

    # ── data collection ───────────────────────────────────────────────────────

    def record_chunks(self, retrieval: list[tuple[Any, float]]) -> None:
        for doc, score in retrieval:
            meta = doc.metadata or {}
            self.chunks.append({
                "source":         meta.get("source", "unknown"),
                "score":          round(float(score), 4),
                "page":           meta.get("page"),
                "chunk_id":       meta.get("chunk_id"),
                "chunk_index":    meta.get("chunk_index"),
                "allowed_groups": meta.get("allowed_groups", "*"),
                "department":     meta.get("department"),
                "text":           doc.page_content.strip(),
            })

    def record_answer(self, answer: str, llm_mode: str) -> None:
        self.answer = answer
        self.llm_mode = llm_mode

    # ── write both sinks ──────────────────────────────────────────────────────

    def write(self) -> None:
        duration_ms = round((time.monotonic() - self._start) * 1000, 1)
        now = datetime.now(timezone.utc)

        filter_active = self.where_filter is not None
        no_chunks = len(self.chunks) == 0
        permission_denied = filter_active and no_chunks

        if permission_denied:
            deny_reason = (
                f"User groups {self.user_groups} did not match any document's "
                f"allowed_groups. Filter: {json.dumps(self.where_filter)}"
            )
        elif no_chunks:
            deny_reason = "No relevant chunks found (empty collection or vague question)"
        else:
            deny_reason = None

        unique_sources = list(dict.fromkeys(c["source"] for c in self.chunks))

        self._write_db(
            now=now,
            duration_ms=duration_ms,
            unique_sources=unique_sources,
            permission_denied=permission_denied,
            deny_reason=deny_reason,
        )
        self._write_file(
            now=now,
            duration_ms=duration_ms,
            unique_sources=unique_sources,
            permission_denied=permission_denied,
            deny_reason=deny_reason,
        )

    # ── PostgreSQL sink ───────────────────────────────────────────────────────

    def _write_db(
        self,
        *,
        now: datetime,
        duration_ms: float,
        unique_sources: list[str],
        permission_denied: bool,
        deny_reason: str | None,
    ) -> None:
        try:
            from app.db.models import QueryAuditLog
            from app.db.session import get_db_session

            record = QueryAuditLog(
                created_at=now,
                user_id=self.user_id,
                user_email=self.user_email,
                user_groups=json.dumps(self.user_groups),
                ip_address=self.ip_address,
                question=self.question,
                collection=self.collection,
                chunks_count=len(self.chunks),
                document_sources=json.dumps(unique_sources),
                permission_denied=permission_denied,
                permission_reason=deny_reason,
                llm_mode=self.llm_mode,
                answer_length=len(self.answer),
                duration_ms=duration_ms,
            )
            with get_db_session() as session:
                session.add(record)
                session.commit()
            logger.debug("Audit DB record written: user=%s", self.user_id)
        except Exception:
            logger.exception("Failed to write audit record to DB")

    # ── File sink ─────────────────────────────────────────────────────────────

    def _write_file(
        self,
        *,
        now: datetime,
        duration_ms: float,
        unique_sources: list[str],
        permission_denied: bool,
        deny_reason: str | None,
    ) -> None:
        if _AUDIT_DIR is None:
            return

        record: dict = {
            "timestamp":   now.isoformat(),
            "duration_ms": duration_ms,
            "user": {
                "id":     self.user_id,
                "email":  self.user_email,
                "groups": self.user_groups,
            },
            "ip_address":  self.ip_address,
            "query":       self.question,
            "collection":  self.collection,
            "filter":      self.where_filter,
            "permission": {
                "denied": permission_denied,
                "reason": deny_reason,
            },
            "chunks_retrieved": len(self.chunks),
            "document_sources": unique_sources,
            # pipeline_trace: ordered log of every node that ran, what it
            # decided, and how long it took.  Empty list = pre-LangGraph
            # pipeline with no stage instrumentation yet.
            "pipeline_trace": self._trace,
            "chunks":      self.chunks,
            "llm_mode":    self.llm_mode,
            "answer_length": len(self.answer),
            "answer":      self.answer,
        }

        ts = now.strftime("%Y%m%d_%H%M%S") + f"_{now.microsecond // 1000:03d}"
        safe_uid = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.user_id)
        file_path = _AUDIT_DIR / f"{ts}_{safe_uid}.json"

        try:
            file_path.write_text(
                json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            logger.debug("Audit file written: %s", file_path.name)
        except Exception:
            logger.exception("Failed to write audit file: %s", file_path)
