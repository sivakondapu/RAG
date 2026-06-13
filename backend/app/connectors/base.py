from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncIterator
from abc import ABC, abstractmethod


@dataclass
class DocumentEvent:
    """Normalised representation of a document change from any source system.

    The queue carries only this metadata — never raw file bytes.
    Workers fetch the actual file from the source using bucket + object_key.
    """

    document_id: str        # PostgreSQL DocumentRecord.id (UUID)
    bucket: str             # e.g. "hr-documents"
    object_key: str         # path within bucket, e.g. "documents/2024_leave.pdf"
    department: str         # e.g. "hr", "finance", "general"
    source_system: str      # "minio" | "sharepoint" | "confluence" | "gdrive"
    event_type: str         # "create" | "update" | "delete"
    content_type: str = "application/octet-stream"
    size_bytes: int = 0
    source_url: str = ""
    author: str = ""
    permissions: list[str] = field(default_factory=list)
    priority: str = "normal"    # "high" | "normal" | "low"
    enqueued_at: str = ""

    def to_json(self) -> bytes:
        return json.dumps(
            {
                "document_id": self.document_id,
                "bucket": self.bucket,
                "object_key": self.object_key,
                "department": self.department,
                "source_system": self.source_system,
                "event_type": self.event_type,
                "content_type": self.content_type,
                "size_bytes": self.size_bytes,
                "source_url": self.source_url,
                "author": self.author,
                "permissions": self.permissions,
                "priority": self.priority,
                "enqueued_at": self.enqueued_at,
            }
        ).encode()

    @classmethod
    def from_json(cls, data: bytes) -> DocumentEvent:
        payload = json.loads(data)
        return cls(**{k: v for k, v in payload.items() if k in cls.__dataclass_fields__})


class BaseConnector(ABC):
    """Abstract base for all source connectors.

    Subclasses implement get_changes() for their specific source system.
    The queue and workers only ever see DocumentEvent — they never import
    source-specific code.
    """

    department: str
    source_system: str

    @abstractmethod
    async def get_changes(self, since: datetime | None = None) -> AsyncIterator[DocumentEvent]:
        """Yield DocumentEvent for every new/modified/deleted document since `since`.
        Pass since=None for a full sync (initial index).
        """
        ...

    async def full_sync(self) -> AsyncIterator[DocumentEvent]:
        async for event in self.get_changes(since=None):
            yield event
