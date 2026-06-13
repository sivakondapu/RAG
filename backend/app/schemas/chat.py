from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str = Field(description="Either user or assistant")
    content: str


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=2)
    top_k: int = Field(default=5, ge=1, le=20)
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    chat_history: list[ChatMessage] = Field(default_factory=list)


class SourceReference(BaseModel):
    source: str
    score: float
    page: int | None = None
    preview: str


class ChatQueryResponse(BaseModel):
    answer: str
    sources: list[SourceReference]
    retrieved_chunks: int
    llm_mode: str

